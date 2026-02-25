# zorin-wallpaper-rotator

Headless wallpaper rotator for Zorin OS (GNOME-based). Runs as a systemd user service and is controlled by a small CLI.

## Features
- Async daemon that downloads landscape wallpapers from Unsplash.
- Skips Unsplash+ / premium candidates (best effort) to avoid watermarked wallpapers.
- GNOME wallpaper updates on a schedule (default 60 minutes, min 10).
- Control via `zorin-wallpaper-rotator` CLI over a Unix socket.
- Pause/resume, and `next` to change immediately without restart.

## Install
From the project root:

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -e .
uv pip install pytest
```

## Systemd user service
Copy the service unit and enable it:

```bash
mkdir -p ~/.config/systemd/user
cp zorin-wallpaper-rotator.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now zorin-wallpaper-rotator
```

If you installed into a virtualenv, edit the unit to point to it:
`ExecStart=/path/to/venv/bin/zorin-wallpaper-rotator daemon`

Stop/disable:

```bash
systemctl --user stop zorin-wallpaper-rotator
systemctl --user disable zorin-wallpaper-rotator
```

## CLI usage
```bash
zorin-wallpaper-rotator start
zorin-wallpaper-rotator stop
zorin-wallpaper-rotator status
zorin-wallpaper-rotator next
zorin-wallpaper-rotator pause
zorin-wallpaper-rotator resume
zorin-wallpaper-rotator config
```

If the daemon is not running, the CLI will suggest starting it with:
`systemctl --user start zorin-wallpaper-rotator`

## Configuration
Config path: `~/.config/zorin-wallpaper-rotator/config.json`

Example:
```json
{
  "interval_minutes": 60,
  "tags": ["landscape", "nature"],
  "width": 3840,
  "height": 2160,
  "cache_size": 20,
  "use_official_api": false,
  "unsplash_access_key": null
}
```

Notes:
- Minimum `interval_minutes` is 10.
- Images are stored in `~/.local/share/zorin-wallpaper-rotator/images/`.
- State/logs are stored in `~/.local/state/zorin-wallpaper-rotator/`.
- `UNSPLASH_ACCESS_KEY` (env) or `unsplash_access_key` (config) enables the official API.

## Tests
```bash
pytest
```
