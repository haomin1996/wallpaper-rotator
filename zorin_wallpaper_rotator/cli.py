import argparse
import json
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

from .config import config_path, load_config, write_default_config

SERVICE_NAME = "zorin-wallpaper-rotator.service"
SOCKET_PATH = Path.home() / ".local" / "state" / "zorin-wallpaper-rotator" / "control.sock"


def main() -> None:
    parser = argparse.ArgumentParser(prog="zorin-wallpaper-rotator")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("start")
    sub.add_parser("stop")
    sub.add_parser("status")
    sub.add_parser("next")
    sub.add_parser("pause")
    sub.add_parser("resume")
    sub.add_parser("config")
    sub.add_parser("daemon")
    sub.add_parser("upvote")
    sub.add_parser("downvote")
    sub.add_parser("tray")

    args = parser.parse_args()

    if args.command == "daemon":
        from .daemon import run as run_daemon
        run_daemon()
        return

    if args.command == "start":
        systemctl(["enable", "--now", SERVICE_NAME])
        return
    if args.command == "stop":
        systemctl(["stop", SERVICE_NAME])
        return

    if args.command == "status":
        response = send_command("status")
        if response:
            s = response.get("state", {})
            next_run = s.get("next_run")
            paused = s.get("paused")
            fav_count = s.get("favorites_count", 0)
            bl_count = s.get("blacklist_count", 0)
            last_path = s.get("last_path")
            print(f"Running: yes")
            print(f"Paused:  {paused}")
            print(f"Next change: {next_run}")
            print(f"Favorites:   {fav_count}")
            print(f"Blacklisted: {bl_count}")
            if last_path:
                print(f"Current: {last_path}")
            return

        active = systemctl(["is-active", SERVICE_NAME], check=False, capture=True)
        if active.returncode != 0:
            print("Service not running.")
            print("Start with: systemctl --user start zorin-wallpaper-rotator")
            return
        print("Service running, but control socket unavailable.")
        return

    if args.command == "config":
        response = send_command("config")
        if response:
            path = response.get("state", {}).get("config_path")
            cfg = response.get("state", {}).get("config")
            print(f"Config path: {path}")
            print(json.dumps(cfg, indent=2))
            return
        path = write_default_config()
        cfg = load_config(path)
        print(f"Config path: {path}")
        print(json.dumps(cfg.to_dict(), indent=2))
        print("Daemon not running; showing local config.")
        return

    if args.command == "tray":
        from .tray import run_tray

        run_tray()
        return

    # Commands sent directly to the daemon via socket
    response = send_command(args.command)
    if not response:
        print("Daemon not running.")
        print("Start with: systemctl --user start zorin-wallpaper-rotator")
        sys.exit(1)

    if response.get("ok"):
        print(response.get("message"))
        state = response.get("state")
        if state:
            print(json.dumps(state, indent=2))
    else:
        print(response.get("message", "Command failed"))
        sys.exit(1)


def systemctl(
    args, check: bool = True, capture: bool = False
) -> subprocess.CompletedProcess:
    cmd = ["systemctl", "--user", *args]
    if capture:
        return subprocess.run(cmd, check=check, capture_output=True, text=True)
    return subprocess.run(cmd, check=check)


def send_command(command: str) -> Dict[str, Any]:
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(str(SOCKET_PATH))
        payload = json.dumps({"cmd": command}) + "\n"
        sock.sendall(payload.encode("utf-8"))
        data = _recv_line(sock)
        sock.close()
        if not data:
            return {}
        return json.loads(data)
    except FileNotFoundError:
        return {}
    except (ConnectionRefusedError, ConnectionResetError, json.JSONDecodeError):
        return {}


def _recv_line(sock: socket.socket) -> str:
    chunks = []
    while True:
        part = sock.recv(4096)
        if not part:
            break
        chunks.append(part)
        if b"\n" in part:
            break
    data = b"".join(chunks).split(b"\n", 1)[0]
    return data.decode("utf-8")


if __name__ == "__main__":
    main()