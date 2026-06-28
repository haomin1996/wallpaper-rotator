"""System tray companion for wallpaper upvote/downvote and control.

Uses AyatanaAppIndicator3 (D-Bus StatusNotifierItem protocol) directly.
Works with Zorin OS's AppIndicators GNOME Shell extension.

Needs:
  - PyGObject (python3-gi) with Gtk 3.0
  - AyatanaAppIndicator3 typelib (gir1.2-ayatanaappindicator3-0.1)
  - Pillow (python3-pil) for the icon

Run from the system Python or a venv with system-site-packages.
"""

import json
import logging
import os
import socket
from pathlib import Path
from typing import Any, Dict, Optional

log = logging.getLogger("zorin_wallpaper_rotator.tray")

SOCKET_PATH = (
    Path.home()
    / ".local"
    / "state"
    / "zorin-wallpaper-rotator"
    / "control.sock"
)


# ---------------------------------------------------------------------------
# Daemon socket communication
# ---------------------------------------------------------------------------

def _send_command(command: str) -> Dict[str, Any]:
    """Send a JSON command to the daemon over the Unix socket."""
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(3)
        sock.connect(str(SOCKET_PATH))
        msg = json.dumps({"cmd": command}) + "\n"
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


# ---------------------------------------------------------------------------
# Tray application
# ---------------------------------------------------------------------------

class TrayApp:
    """AppIndicator-based tray icon for wallpaper control."""

    def __init__(self) -> None:
        # Ensure Gtk + AppIndicator are available
        import gi
        gi.require_version("Gtk", "3.0")
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import Gtk, GLib
        from gi.repository import AyatanaAppIndicator3
        self.Gtk = Gtk
        self.GLib = GLib
        self.AyatanaAppIndicator3 = AyatanaAppIndicator3

        self._status: Dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    def run(self) -> None:
        indicator = self._create_indicator()
        self._menu = self._build_menu()
        indicator.set_menu(self._menu)
        self._poll_status()  # safe now: menu items exist

        # Poll status every 5 seconds
        self.GLib.timeout_add_seconds(5, self._poll_callback)

        self.Gtk.main()

    # ------------------------------------------------------------------
    # AppIndicator
    # ------------------------------------------------------------------

    def _create_indicator(self):
        """Create the AyatanaAppIndicator and set its icon."""
        indicator = self.AyatanaAppIndicator3.Indicator.new(
            "zorin-wallpaper-rotator",
            self._get_icon_path(),
            self.AyatanaAppIndicator3.IndicatorCategory.APPLICATION_STATUS,
        )
        indicator.set_status(self.AyatanaAppIndicator3.IndicatorStatus.ACTIVE)
        return indicator

    def _get_icon_path(self) -> str:
        """Return a path to the icon PNG or an icon name.

        We generate a small icon image at startup so the indicator has
        something to show even if Pillow happens to not be installed
        (fallback: use a built-in icon name).
        """
        try:
            from PIL import Image, ImageDraw
            from io import BytesIO
        except ImportError:
            log.warning("Pillow not available; using fallback icon name")
            return "computer"

        icon_dir = Path.home() / ".local" / "share" / "zorin-wallpaper-rotator"
        icon_dir.mkdir(parents=True, exist_ok=True)
        icon_path = icon_dir / "tray-icon.png"

        # Only regenerate if it doesn't already exist
        if icon_path.exists():
            return str(icon_path)

        img = Image.new("RGBA", (22, 22), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        # Blue circle background
        draw.ellipse([1, 1, 21, 21], fill=(80, 140, 220, 255))
        # Mountain silhouette
        draw.polygon([(3, 17), (8, 7), (13, 17)], fill=(255, 255, 255, 200))
        draw.polygon([(10, 17), (15, 5), (20, 17)], fill=(255, 255, 255, 180))
        # Sun
        draw.ellipse([16, 4, 20, 8], fill=(255, 220, 80, 220))
        img.save(icon_path, format="PNG")
        log.info("Tray icon saved to %s", icon_path)
        return str(icon_path)

    # ------------------------------------------------------------------
    # Menu
    # ------------------------------------------------------------------

    def _build_menu(self) -> Any:  # Gtk.Menu
        menu = self.Gtk.Menu()

        # Status label (disabled)
        status_item = self.Gtk.MenuItem(label="Wallpaper Rotator")
        status_item.set_sensitive(False)
        menu.append(status_item)
        menu.append(self.Gtk.SeparatorMenuItem())

        # Upvote
        self._upvote_item = self.Gtk.MenuItem(label="👍 Upvote (0)")
        self._upvote_item.connect("activate", lambda _w: self._do_upvote())
        menu.append(self._upvote_item)

        # Downvote
        self._downvote_item = self.Gtk.MenuItem(label="👎 Downvote")
        self._downvote_item.connect("activate", lambda _w: self._do_downvote())
        menu.append(self._downvote_item)

        menu.append(self.Gtk.SeparatorMenuItem())

        # Next wallpaper
        self._next_item = self.Gtk.MenuItem(label="⏭ Next")
        self._next_item.connect("activate", lambda _w: self._do_next())
        menu.append(self._next_item)

        # Pause / Resume toggle
        self._pause_item = self.Gtk.MenuItem(label="⏸ Pause")
        self._pause_item.connect("activate", lambda _w: self._do_toggle_pause())
        menu.append(self._pause_item)

        menu.append(self.Gtk.SeparatorMenuItem())

        # Quit
        quit_item = self.Gtk.MenuItem(label="❌ Quit")
        quit_item.connect("activate", lambda _w: self._quit())
        menu.append(quit_item)

        menu.show_all()
        return menu

    def _refresh_menu_labels(self) -> None:
        """Update dynamic menu labels from latest status."""
        if not hasattr(self, "_upvote_item"):
            return
        s = self._status
        fav_count = s.get("favorites_count", 0)
        paused = s.get("paused", False)
        self._upvote_item.set_label(f"👍 Upvote ({fav_count})")
        pause_label = "▶ Resume" if paused else "⏸ Pause"
        self._pause_item.set_label(pause_label)

    # ------------------------------------------------------------------
    # Action handlers
    # ------------------------------------------------------------------

    def _do_upvote(self) -> None:
        _send_command("upvote")
        self._poll_status()

    def _do_downvote(self) -> None:
        _send_command("downvote")
        self._poll_status()

    def _do_next(self) -> None:
        _send_command("next")
        self._poll_status()

    def _do_toggle_pause(self) -> None:
        paused = self._status.get("paused", False)
        _send_command("resume" if paused else "pause")
        self._poll_status()

    def _quit(self) -> None:
        self.Gtk.main_quit()

    # ------------------------------------------------------------------
    # Polling
    # ------------------------------------------------------------------

    def _poll_callback(self) -> bool:
        """GLib timeout callback — returns True to keep ticking."""
        self._poll_status()
        return True

    def _poll_status(self) -> None:
        resp = _send_command("status")
        if resp.get("ok") and "state" in resp:
            self._status = resp["state"]
            self._refresh_menu_labels()


def run_tray() -> None:
    """Entry point for the tray companion process."""
    app = TrayApp()
    app.run()


if __name__ == "__main__":
    run_tray()