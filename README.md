# zorin-wallpaper-rotator

Headless wallpaper rotator for Zorin OS (GNOME-based). Runs as a systemd user
service, controlled via CLI or an optional system tray icon.

## Features
- Async daemon that downloads landscape wallpapers from Unsplash.
- Skips Unsplash+ / premium candidates (best effort) to avoid watermarked wallpapers.
- Wallpaper rotation on a schedule (default 60 min, minimum 10).
- **👍 Upvote** — add the current wallpaper to a favorites rotation pool.
- **👎 Downvote** — blacklist a wallpaper so it never shows up again.
- **Smart selection** — each rotation picks from your upvoted favorites with
  configurable probability (default 30%), otherwise downloads fresh from Unsplash.
- Control via `zorin-wallpaper-rotator` CLI over a Unix socket.
- Optional **system tray icon** for one-click upvote / downvote / next / pause.
- Pause/resume, and `next` to change immediately without restart.

## Install

From the project root:

```bash
# Create and activate virtualenv
uv venv .venv
source .venv/bin/activate

# Install the daemon (required)
uv pip install -e .

# Install the tray icon dependencies (optional, for the widget)
uv pip install -e '.[tray]'

# Install test dependencies (optional)
uv pip install pytest
```

## Deploy the daemon

Copy the service unit and enable it:

```bash
mkdir -p ~/.config/systemd/user
cp zorin-wallpaper-rotator.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now zorin-wallpaper-rotator
```

If your virtualenv is at a different path, edit the `ExecStart=` line in the
unit file to point to your venv's `zorin-wallpaper-rotator` binary.

Check status:

```bash
systemctl --user status zorin-wallpaper-rotator
```

## Deploy the tray icon (optional widget)

The tray icon uses the Ayatana AppIndicator protocol (D-Bus StatusNotifierItem),
compatible with Zorin OS's built-in AppIndicators GNOME Shell extension.

### System dependencies

Install these system packages (required for the tray):

```bash
sudo apt install python3-gi python3-pil gir1.2-ayatanaappindicator3-0.1
```

### Deploy

```bash
# Copy the service unit
cp zorin-wallpaper-rotator-tray.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now zorin-wallpaper-rotator-tray
```

> **Note**: The tray companion is designed to run from a **Python 3.12 venv
> with `--system-site-packages`** (to access gi/PyGObject). See
> `pyproject.toml` for details. The unit file references
> `.venv-tray` — if your setup differs, adjust `ExecStart` accordingly.

> **Tip**: If you prefer not to run it as a systemd service, add
> `zorin-wallpaper-rotator tray` to your desktop environment's startup
> applications instead.

## CLI usage

```bash
zorin-wallpaper-rotator start
zorin-wallpaper-rotator stop
zorin-wallpaper-rotator status
zorin-wallpaper-rotator next
zorin-wallpaper-rotator pause
zorin-wallpaper-rotator resume
zorin-wallpaper-rotator config
zorin-wallpaper-rotator upvote
zorin-wallpaper-rotator downvote
zorin-wallpaper-rotator tray       # start the tray icon (foreground)
```

If the daemon is not running, the CLI will suggest starting it with:
`systemctl --user start zorin-wallpaper-rotator`

## Voting & smart rotation

- **Upvote** (`zorin-wallpaper-rotator upvote`) — adds the current wallpaper
  to your favorites pool. Upvoted wallpapers are protected from cache pruning.
- **Downvote** (`zorin-wallpaper-rotator downvote`) — blacklists the current
  wallpaper so it's never shown again, removes it from favorites if present,
  and immediately skips to the next wallpaper.
- Each time the wallpaper changes, the daemon rolls a random number. If it
  falls below `favorite_probability` (default 0.3 → 30%), it picks a random
  wallpaper from your favorites instead of downloading a new one.
- Files for downvoted wallpapers are still eligible for cache pruning (only
  their SHA is blacklisted).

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
  "unsplash_access_key": null,
  "favorite_probability": 0.3
}
```

Notes:
- Minimum `interval_minutes` is 10.
- `favorite_probability` is a float between 0.0 (never pick favorites) and
  1.0 (always pick favorites if any are available).
- Images are stored in `~/.local/share/zorin-wallpaper-rotator/images/`.
- State/logs are stored in `~/.local/state/zorin-wallpaper-rotator/`.
- `UNSPLASH_ACCESS_KEY` (env) or `unsplash_access_key` (config) enables the
  official API.

## Tests

```bash
pytest
```