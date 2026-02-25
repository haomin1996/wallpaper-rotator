import os
from pathlib import Path

from zorin_wallpaper_rotator.cache import prune_cache


def test_prune_cache_keeps_newest(tmp_path: Path) -> None:
    files = []
    for name in ["a.jpg", "b.jpg", "c.jpg"]:
        path = tmp_path / name
        path.write_text("x", encoding="utf-8")
        files.append(path)

    # Set mtimes so c is newest, a oldest
    now = 100000
    os.utime(files[0], (now - 20, now - 20))
    os.utime(files[1], (now - 10, now - 10))
    os.utime(files[2], (now, now))

    deleted = prune_cache(tmp_path, cache_size=2)
    remaining = {p.name for p in tmp_path.iterdir()}
    assert "a.jpg" not in remaining
    assert "b.jpg" in remaining
    assert "c.jpg" in remaining
    assert any(p.name == "a.jpg" for p in deleted)
