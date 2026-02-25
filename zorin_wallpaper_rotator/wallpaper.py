import subprocess
from pathlib import Path


def set_wallpaper(path: Path) -> None:
    abs_path = path.expanduser().resolve()
    uri = f"file://{abs_path.as_posix()}"

    cmds = [
        [
            "gsettings",
            "set",
            "org.gnome.desktop.background",
            "picture-uri",
            uri,
        ],
        [
            "gsettings",
            "set",
            "org.gnome.desktop.background",
            "picture-uri-dark",
            uri,
        ],
        [
            "gsettings",
            "set",
            "org.gnome.desktop.background",
            "picture-options",
            "zoom",
        ],
    ]

    for cmd in cmds:
        subprocess.run(cmd, check=True)
