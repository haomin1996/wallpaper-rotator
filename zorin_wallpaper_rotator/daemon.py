import asyncio
import contextlib
import hashlib
import json
import logging
import os
import random
import signal
import socket
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Set

import aiohttp

from .cache import prune_cache
from .config import Config, config_path, ensure_dirs, images_dir, load_config, state_dir
from .logging_config import setup_logging
from .state import State, load_state, next_run_datetime, save_state, touch_next_run
from .unsplash import UnsplashError, fetch_image_bytes
from .wallpaper import set_wallpaper

SOCKET_PATH = state_dir() / "control.sock"


class WallpaperDaemon:
    def __init__(self) -> None:
        self.logger = logging.getLogger("zorin_wallpaper_rotator")
        self.config: Config = load_config()
        self.state: State = load_state()
        self.server: Optional[asyncio.AbstractServer] = None
        self.session: Optional[aiohttp.ClientSession] = None
        self.download_lock = asyncio.Lock()
        self.shutdown_event = asyncio.Event()

    async def run(self) -> None:
        ensure_dirs()
        setup_logging()

        if self._socket_in_use(SOCKET_PATH):
            self.logger.error("Control socket already in use: %s", SOCKET_PATH)
            raise SystemExit(1)
        if SOCKET_PATH.exists():
            SOCKET_PATH.unlink()

        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=60),
            headers={
                "User-Agent": "zorin-wallpaper-rotator/0.1 (+https://unsplash.com)",
                "Accept": "image/*,*/*;q=0.8",
            },
        )

        self.server = await asyncio.start_unix_server(
            self.handle_client, path=str(SOCKET_PATH)
        )

        # Trigger an immediate run on startup for testing convenience.
        if not self.state.paused:
            asyncio.create_task(self.run_once(manual=False))

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, self.shutdown_event.set)
            except NotImplementedError:
                pass

        scheduler_task = asyncio.create_task(self.scheduler_loop())

        try:
            await self.shutdown_event.wait()
        finally:
            scheduler_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await scheduler_task
            await self._shutdown()

    async def _shutdown(self) -> None:
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        if self.session:
            await self.session.close()
        if SOCKET_PATH.exists():
            SOCKET_PATH.unlink()

    async def scheduler_loop(self) -> None:
        self.logger.info("Scheduler started")
        while True:
            if self.state.paused:
                await asyncio.sleep(30)
                continue

            next_run = next_run_datetime(self.state)
            now = datetime.now(timezone.utc)
            if not next_run:
                next_run = now
            delay = (next_run - now).total_seconds()

            if delay > 0:
                await asyncio.sleep(min(delay, 30))
                continue

            try:
                await self.run_once(manual=False)
            except Exception as exc:
                self.logger.error("Scheduled run failed: %s", exc)
                await asyncio.sleep(30)

    async def run_once(self, manual: bool, max_attempts: Optional[int] = None) -> None:
        async with self.download_lock:
            self.logger.info("Picking next wallpaper")

            # Maybe pick from favorites instead of downloading
            favorite_path = self._pick_favorite()
            if favorite_path is not None:
                await asyncio.to_thread(set_wallpaper, favorite_path)
                self.state.last_path = str(favorite_path)
                # last_sha stays unchanged — the file is already known
                if not (manual and self.state.paused):
                    touch_next_run(self.state, self.config.interval_minutes)
                save_state(self.state)
                self.logger.info("Wallpaper from favorites: %s", favorite_path)
                return

            # Otherwise download from Unsplash
            self.logger.info("Downloading wallpaper from Unsplash")
            path, sha, photo_id = await self.download_with_retries(max_attempts)
            await asyncio.to_thread(set_wallpaper, path)

            self.state.last_path = str(path)
            self.state.last_sha = sha
            self.state.last_photo_id = photo_id
            self.state.history = (self.state.history + [sha])[-20:]
            if photo_id:
                self.state.photo_ids = (self.state.photo_ids + [photo_id])[-50:]

            if not (manual and self.state.paused):
                touch_next_run(self.state, self.config.interval_minutes)
            save_state(self.state)

            protected = self._favorite_file_set()
            await asyncio.to_thread(prune_cache, images_dir(), self.config.cache_size, protected)
            self.logger.info("Wallpaper updated: %s", path)

    def _pick_favorite(self) -> Optional[Path]:
        """Randomly pick a wallpaper from the upvoted favorites pool.

        Returns a Path if one was selected, or None to proceed with download.
        """
        prob = self.config.favorite_probability
        if prob <= 0.0:
            return None
        if not self.state.favorites:
            return None
        if random.random() > prob:
            return None

        # Filter to favorites whose files still exist and are not blacklisted
        blacklist_shas = set(self.state.blacklist)
        blacklist_pids = set(self.state.blacklisted_photo_ids)
        eligible = [
            fav
            for fav in self.state.favorites
            if fav.get("sha") not in blacklist_shas
            and fav.get("photo_id") not in blacklist_pids
        ]
        if not eligible:
            return None

        # Check which files actually exist on disk
        valid: list[tuple[Dict[str, str], Path]] = []
        for fav in eligible:
            p = Path(fav["filepath"])
            if p.is_file():
                valid.append((fav, p))
        if not valid:
            return None

        chosen_fav, chosen_path = random.choice(valid)
        self.logger.info("Picked favorite wallpaper: %s", chosen_fav.get("sha", "")[:12])
        return chosen_path

    def _favorite_file_set(self) -> Set[Path]:
        """Return the set of file paths for upvoted favorites."""
        return {Path(fav["filepath"]).resolve() for fav in self.state.favorites if fav.get("filepath")}

    async def download_with_retries(
        self, max_attempts: Optional[int] = None
    ) -> tuple[Path, str, Optional[str]]:
        backoff = 1
        attempts = 0
        while True:
            attempts += 1
            try:
                return await self.download_unique()
            except Exception as exc:
                self.logger.error("Download failed: %s", exc)
                if max_attempts and attempts >= max_attempts:
                    raise UnsplashError(
                        f"Download failed after {attempts} attempts: {exc}"
                    ) from exc
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def download_unique(self) -> tuple[Path, str, Optional[str]]:
        assert self.session is not None

        blacklist_shas = set(self.state.blacklist)
        blacklist_pids = set(self.state.blacklisted_photo_ids)

        attempts = 0
        while attempts < 5:
            attempts += 1
            data, photo_id = await fetch_image_bytes(
                self.session, self.config, self.state, self.logger
            )
            sha = hashlib.sha256(data).hexdigest()

            # Reject duplicates and blacklisted images
            if sha in set(self.state.history[-20:]):
                self.logger.info("Duplicate image detected; retrying")
                await asyncio.sleep(0)
                continue
            if sha in blacklist_shas:
                self.logger.info("Blacklisted image (SHA) detected; retrying")
                await asyncio.sleep(0)
                continue
            if photo_id and photo_id in blacklist_pids:
                self.logger.info("Blacklisted photo (ID) detected; retrying")
                await asyncio.sleep(0)
                continue

            filename = self._filename(sha)
            final_path = images_dir() / filename
            tmp_path = images_dir() / f".{filename}.tmp"
            await asyncio.to_thread(tmp_path.write_bytes, data)
            os.replace(tmp_path, final_path)
            return final_path, sha, photo_id

        raise UnsplashError("Too many duplicate downloads")

    def _filename(self, sha: str) -> str:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        return f"{timestamp}_{sha[:12]}.jpg"

    async def handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            raw = await reader.readline()
            if not raw:
                return
            try:
                request = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                await self._send(writer, ok=False, message="Invalid JSON")
                return

            cmd = request.get("cmd")
            if cmd == "status":
                await self._send(writer, ok=True, message="status", state=self._status_dict())
            elif cmd == "next":
                try:
                    await self.run_once(manual=True, max_attempts=5)
                    await self._send(
                        writer, ok=True, message="changed", state=self._status_dict()
                    )
                except Exception as exc:
                    await self._send(
                        writer, ok=False, message=f"next failed: {exc}"
                    )
            elif cmd == "pause":
                self.state.paused = True
                save_state(self.state)
                await self._send(writer, ok=True, message="paused", state=self._status_dict())
            elif cmd == "resume":
                self.state.paused = False
                touch_next_run(self.state, self.config.interval_minutes)
                save_state(self.state)
                await self._send(writer, ok=True, message="resumed", state=self._status_dict())
            elif cmd == "config":
                await self._send(
                    writer,
                    ok=True,
                    message="config",
                    state={"config_path": str(config_path()), "config": self.config.to_dict()},
                )
            elif cmd == "upvote":
                await self._handle_upvote(writer)
            elif cmd == "downvote":
                await self._handle_downvote(writer)
            else:
                await self._send(writer, ok=False, message="Unknown command")
        except Exception as exc:
            self.logger.error("Control error: %s", exc)
            await self._send(writer, ok=False, message="Internal error")
        finally:
            writer.close()
            await writer.wait_closed()

    async def _handle_upvote(self, writer: asyncio.StreamWriter) -> None:
        sha = self.state.last_sha
        last_path = self.state.last_path
        if not sha or not last_path:
            await self._send(writer, ok=False, message="No current wallpaper to upvote")
            return

        # Check if already favorited
        if any(fav.get("sha") == sha for fav in self.state.favorites):
            await self._send(
                writer, ok=True, message="already upvoted", state=self._status_dict()
            )
            return

        self.state.favorites.append(
            {
                "sha": sha,
                "filepath": last_path,
                "photo_id": self.state.last_photo_id or "",
                "added_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        # Remove from blacklist if it was there
        self.state.blacklist = [h for h in self.state.blacklist if h != sha]
        save_state(self.state)
        self.logger.info("Upvoted wallpaper: %s", sha[:12])
        await self._send(writer, ok=True, message="upvoted", state=self._status_dict())

    async def _handle_downvote(self, writer: asyncio.StreamWriter) -> None:
        sha = self.state.last_sha
        if not sha:
            await self._send(writer, ok=False, message="No current wallpaper to downvote")
            return

        # Add SHA to blacklist
        if sha not in self.state.blacklist:
            self.state.blacklist.append(sha)

        # Also blacklist photo_id (catches same photo served at different sizes)
        photo_id = self.state.last_photo_id
        if photo_id and photo_id not in self.state.blacklisted_photo_ids:
            self.state.blacklisted_photo_ids.append(photo_id)

        # Remove from favorites if present
        self.state.favorites = [fav for fav in self.state.favorites if fav.get("sha") != sha]

        save_state(self.state)
        self.logger.info("Downvoted wallpaper: %s (photo_id=%s)", sha[:12], photo_id or "none")

        # Trigger next wallpaper immediately
        try:
            await self.run_once(manual=True, max_attempts=5)
            await self._send(
                writer, ok=True, message="downvoted, skipping to next", state=self._status_dict()
            )
        except Exception as exc:
            await self._send(
                writer, ok=False, message=f"downvoted but next failed: {exc}"
            )

    async def _send(self, writer: asyncio.StreamWriter, **payload: Any) -> None:
        data = json.dumps(payload) + "\n"
        writer.write(data.encode("utf-8"))
        await writer.drain()

    def _status_dict(self) -> Dict[str, Any]:
        return {
            "paused": self.state.paused,
            "next_run": self.state.next_run,
            "last_path": self.state.last_path,
            "last_sha": self.state.last_sha[:16] if self.state.last_sha else None,
            "last_photo_id": self.state.last_photo_id,
            "favorites_count": len(self.state.favorites),
            "blacklist_count": len(self.state.blacklist),
        }

    def _socket_in_use(self, path: Path) -> bool:
        if not path.exists():
            return False
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.connect(str(path))
            return True
        except OSError:
            return False
        finally:
            sock.close()


def run() -> None:
    daemon = WallpaperDaemon()
    asyncio.run(daemon.run())