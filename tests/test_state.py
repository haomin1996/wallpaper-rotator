from datetime import datetime, timezone
from pathlib import Path

from zorin_wallpaper_rotator.state import State, next_run_datetime, save_state, load_state, touch_next_run


def test_state_save_load(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    state = State(paused=True, next_run="2020-01-01T00:00:00+00:00", history=["x"])
    save_state(state, path)
    loaded = load_state(path)
    assert loaded.paused is True
    assert loaded.next_run == "2020-01-01T00:00:00+00:00"
    assert loaded.history == ["x"]


def test_touch_next_run_sets_future() -> None:
    state = State()
    touch_next_run(state, 10)
    dt = next_run_datetime(state)
    assert dt is not None
    assert dt > datetime.now(timezone.utc)
