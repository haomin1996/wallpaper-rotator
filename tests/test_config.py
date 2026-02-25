import json
from pathlib import Path

import pytest

from zorin_wallpaper_rotator.config import ConfigError, load_config


def write_config(tmp_path: Path, data) -> Path:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_invalid_interval(tmp_path: Path) -> None:
    path = write_config(tmp_path, {"interval_minutes": 5})
    with pytest.raises(ConfigError):
        load_config(path)


def test_invalid_width(tmp_path: Path) -> None:
    path = write_config(tmp_path, {"width": -1})
    with pytest.raises(ConfigError):
        load_config(path)


def test_env_overrides_access_key(tmp_path: Path, monkeypatch) -> None:
    path = write_config(tmp_path, {})
    monkeypatch.setenv("UNSPLASH_ACCESS_KEY", "abc")
    cfg = load_config(path)
    assert cfg.unsplash_access_key == "abc"
