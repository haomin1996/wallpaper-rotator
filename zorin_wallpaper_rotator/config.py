import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

APP_NAME = "zorin-wallpaper-rotator"


def config_dir() -> Path:
    return Path.home() / ".config" / APP_NAME


def state_dir() -> Path:
    return Path.home() / ".local" / "state" / APP_NAME


def images_dir() -> Path:
    return Path.home() / ".local" / "share" / APP_NAME / "images"


def config_path() -> Path:
    return config_dir() / "config.json"


@dataclass
class Config:
    interval_minutes: int = 60
    tags: List[str] = field(default_factory=lambda: ["landscape", "nature"])
    width: int = 3840
    height: int = 2160
    cache_size: int = 20
    use_official_api: bool = False
    unsplash_access_key: Optional[str] = None
    favorite_probability: float = 0.3

    def to_dict(self) -> Dict[str, Any]:
        return {
            "interval_minutes": self.interval_minutes,
            "tags": self.tags,
            "width": self.width,
            "height": self.height,
            "cache_size": self.cache_size,
            "use_official_api": self.use_official_api,
            "unsplash_access_key": self.unsplash_access_key,
            "favorite_probability": self.favorite_probability,
        }


class ConfigError(Exception):
    pass


def _require_int(name: str, value: Any) -> int:
    if not isinstance(value, int):
        raise ConfigError(f"{name} must be an integer")
    return value


def _require_bool(name: str, value: Any) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{name} must be a boolean")
    return value


def _require_float(name: str, value: Any) -> float:
    if not isinstance(value, (int, float)):
        raise ConfigError(f"{name} must be a number")
    val = float(value)
    if val < 0.0 or val > 1.0:
        raise ConfigError(f"{name} must be between 0.0 and 1.0")
    return val


def _require_str_list(name: str, value: Any) -> List[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{name} must be a list of strings")
    return value


def load_config(path: Optional[Path] = None) -> Config:
    path = path or config_path()
    if not path.exists():
        return Config(unsplash_access_key=os.environ.get("UNSPLASH_ACCESS_KEY"))

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in {path}") from exc

    cfg = Config()
    if "interval_minutes" in data:
        cfg.interval_minutes = _require_int("interval_minutes", data["interval_minutes"])
    if "tags" in data:
        cfg.tags = _require_str_list("tags", data["tags"])
    if "width" in data:
        cfg.width = _require_int("width", data["width"])
    if "height" in data:
        cfg.height = _require_int("height", data["height"])
    if "cache_size" in data:
        cfg.cache_size = _require_int("cache_size", data["cache_size"])
    if "use_official_api" in data:
        cfg.use_official_api = _require_bool("use_official_api", data["use_official_api"])
    if "unsplash_access_key" in data:
        val = data["unsplash_access_key"]
        if val is not None and not isinstance(val, str):
            raise ConfigError("unsplash_access_key must be a string or null")
        cfg.unsplash_access_key = val
    if "favorite_probability" in data:
        cfg.favorite_probability = _require_float("favorite_probability", data["favorite_probability"])

    if cfg.interval_minutes < 10:
        raise ConfigError("interval_minutes must be >= 10")
    if cfg.width <= 0 or cfg.height <= 0:
        raise ConfigError("width and height must be positive")
    if cfg.cache_size <= 0:
        raise ConfigError("cache_size must be positive")
    if not cfg.tags:
        cfg.tags = ["landscape", "nature"]

    env_key = os.environ.get("UNSPLASH_ACCESS_KEY")
    if env_key:
        cfg.unsplash_access_key = env_key

    return cfg


def ensure_dirs() -> None:
    config_dir().mkdir(parents=True, exist_ok=True)
    state_dir().mkdir(parents=True, exist_ok=True)
    images_dir().mkdir(parents=True, exist_ok=True)


def write_default_config(path: Optional[Path] = None) -> Path:
    path = path or config_path()
    if path.exists():
        return path
    ensure_dirs()
    cfg = Config(unsplash_access_key=None)
    path.write_text(json.dumps(cfg.to_dict(), indent=2) + "\n", encoding="utf-8")
    return path
