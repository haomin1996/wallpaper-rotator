import asyncio
import contextlib
import hashlib
import json
import logging
import os
import signal
import socket
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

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
            self.logger.info("Downloading wallpaper")
            path, sha, photo_id = await self.download_with_retries(max_attempts)
            await asyncio.to_thread(set_wallpaper, path)

            self.state.last_path = str(path)
            self.state.history = (self.state.history + [sha])[-20:]
            if photo_id:
                self.state.photo_ids = (self.state.photo_ids + [photo_id])[-50:]

            if not (manual and self.state.paused):
                touch_next_run(self.state, self.config.interval_minutes)
            save_state(self.state)

            await asyncio.to_thread(prune_cache, images_dir(), self.config.cache_size)
            self.logger.info("Wallpaper updated: %s", path)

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
        attempts = 0
        while attempts < 5:
            attempts += 1
            data, photo_id = await fetch_image_bytes(
                self.session, self.config, self.state, self.logger
            )
            sha = hashlib.sha256(data).hexdigest()
            if sha in set(self.state.history[-20:]):
                self.logger.info("Duplicate image detected; retrying")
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
                await self._send(writer, ok=True, message="status", state=self._state())
            elif cmd == "next":
                try:
                    await self.run_once(manual=True, max_attempts=5)
                    await self._send(
                        writer, ok=True, message="changed", state=self._state()
                    )
                except Exception as exc:
                    await self._send(
                        writer, ok=False, message=f"next failed: {exc}"
                    )
            elif cmd == "pause":
                self.state.paused = True
                save_state(self.state)
                await self._send(writer, ok=True, message="paused", state=self._state())
            elif cmd == "resume":
                self.state.paused = False
                touch_next_run(self.state, self.config.interval_minutes)
                save_state(self.state)
                await self._send(writer, ok=True, message="resumed", state=self._state())
            elif cmd == "config":
                await self._send(
                    writer,
                    ok=True,
                    message="config",
                    state={"config_path": str(config_path()), "config": self.config.to_dict()},
                )
            else:
                await self._send(writer, ok=False, message="Unknown command")
        except Exception as exc:
            self.logger.error("Control error: %s", exc)
            await self._send(writer, ok=False, message="Internal error")
        finally:
            writer.close()
            await writer.wait_closed()

    async def _send(self, writer: asyncio.StreamWriter, **payload: Any) -> None:
        data = json.dumps(payload) + "\n"
        writer.write(data.encode("utf-8"))
        await writer.drain()

    def _state(self) -> Dict[str, Any]:
        return {
            "paused": self.state.paused,
            "next_run": self.state.next_run,
            "last_path": self.state.last_path,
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
