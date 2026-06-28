"""System tray companion for wallpaper upvote/downvote and control.

This runs as a separate process alongside the daemon and communicates
over the same Unix socket the CLI uses.
"""

import json
import logging
import os
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from .daemon import SOCKET_PATH

log = logging.getLogger("zorin_wallpaper_rotator.tray")


def _send_command(command: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Send a JSON command to the daemon over the Unix socket."""
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(3)
        sock.connect(str(SOCKET_PATH))
        msg = json.dumps({"cmd": command, **(payload or {})}) + "\n"
        sock.sendall(msg.encode("utf-8"))
        chunks = []
        while True:
            part = sock.recv(4096)
            if not part:
                break
            chunks.append(part)
            if b"\n" in part:
                break
        sock.close()
        data = b"".join(chunks).split(b"\n", 1)[0]
        return json.loads(data.decode("utf-8"))
    except (FileNotFoundError, ConnectionRefusedError, OSError, json.JSONDecodeError) as exc:
        log.debug("Socket error: %s", exc)
        return {}


class TrayApp:
    """System tray icon for wallpaper control.

    Requires pystray and Pillow.  If import fails, emits a clear error.
    """

    def __init__(self) -> None:
        self._status: Dict[str, Any] = {}
        self._lock = threading.Lock()
        self._run_event = threading.Event()
        self._poll_thread: Optional[threading.Thread] = None

    def run(self) -> None:
        try:
            import pystray
            from PIL import Image, ImageDraw, ImageFont
        except ImportError as exc:
            msg = (
                f"Cannot start tray: missing dependency ({exc}).\n"
                "Install with: uv pip install 'zorin-wallpaper-rotator[tray]'"
            )
            print(msg)
            log.error(msg)
            raise SystemExit(1) from exc

        self._poll_status()
        self._poll_thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._poll_thread.start()

        icon_image = self._create_default_icon()

        def _build_menu() -> pystray.Menu:
            with self._lock:
                s = self._status
            paused = s.get("paused", False)
            last_path = s.get("last_path")
            fav_count = s.get("favorites_count", 0)
            bl_count = s.get("blacklist_count", 0)

            # Build status label
            if last_path:
                fname = Path(last_path).name
                if len(fname) > 40:
                    fname = fname[:37] + "..."
                status_text = f"🖼 {fname}"
            else:
                status_text = "🖼 No wallpaper yet"

            pause_label = "▶ Resume" if paused else "⏸ Pause"

            return pystray.Menu(
                pystray.MenuItem(status_text, None, enabled=False),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    f"👍 Upvote ({fav_count})",
                    self._upvote,
                    default=False,
                ),
                pystray.MenuItem("👎 Downvote", self._downvote),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("⏭ Next", self._next),
                pystray.MenuItem(pause_label, self._toggle_pause),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("❌ Quit", self._quit),
            )

        icon = pystray.Icon("zorin-wallpaper-rotator", icon_image, "Wallpaper Rotator")
        icon.menu = _build_menu

        def _on_clicked(icon_ptr, item_ptr) -> None:
            # pystray calls the item's action directly; this is a no-op fallback
            pass

        icon.run(pystray.MenuItem("", _on_clicked))

    # ------------------------------------------------------------------
    # Menu actions
    # ------------------------------------------------------------------

    def _upvote(self) -> None:
        resp = _send_command("upvote")
        if resp.get("ok"):
            log.info("Upvoted current wallpaper")
        else:
            log.warning("Upvote failed: %s", resp.get("message"))
        self._poll_status()

    def _downvote(self) -> None:
        resp = _send_command("downvote")
        if resp.get("ok"):
            log.info("Downvoted current wallpaper, skipping to next")
        else:
            log.warning("Downvote failed: %s", resp.get("message"))
        self._poll_status()

    def _next(self) -> None:
        resp = _send_command("next")
        if resp.get("ok"):
            log.info("Skipped to next wallpaper")
        else:
            log.warning("Next failed: %s", resp.get("message"))
        self._poll_status()

    def _toggle_pause(self) -> None:
        with self._lock:
            paused = self._status.get("paused", False)
        cmd = "resume" if paused else "pause"
        resp = _send_command(cmd)
        if resp.get("ok"):
            log.info("Toggled pause: %s", resp.get("message"))
        else:
            log.warning("Toggle failed: %s", resp.get("message"))
        self._poll_status()

    def _quit(self) -> None:
        os._exit(0)

    # ------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------

    def _poll_loop(self) -> None:
        while not self._run_event.is_set():
            self._poll_status()
            self._run_event.wait(timeout=5)

    def _poll_status(self) -> None:
        resp = _send_command("status")
        if resp.get("ok") and "state" in resp:
            with self._lock:
                self._status = resp["state"]

    # ------------------------------------------------------------------
    # Icon
    # ------------------------------------------------------------------

    @staticmethod
    def _create_default_icon():
        """Create a simple 64x64 icon with a mountain/wallpaper motif."""
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        # Background circle
        draw.ellipse([2, 2, 62, 62], fill=(80, 140, 220, 255))
        # Simplified mountain shape
        draw.polygon([(10, 50), (25, 20), (40, 50)], fill=(255, 255, 255, 200))
        draw.polygon([(30, 50), (45, 15), (55, 50)], fill=(255, 255, 255, 180))
        # Sun
        draw.ellipse([42, 8, 56, 22], fill=(255, 220, 80, 220))

        return img


def run_tray() -> None:
    """Entry point for the tray companion process."""
    app = TrayApp()
    app.run()


if __name__ == "__main__":
    run_tray()