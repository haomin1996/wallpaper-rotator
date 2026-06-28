from pathlib import Path
from typing import List, Set


def _sorted_by_mtime(files: List[Path]) -> List[Path]:
    return sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)


def prune_cache(
    images_dir: Path,
    cache_size: int,
    protected_paths: Set[Path] = set(),
) -> List[Path]:
    images = [p for p in images_dir.iterdir() if p.is_file()]
    keep = _sorted_by_mtime(images)[:cache_size]
    keep_set = {p.resolve() for p in keep} | {p.resolve() for p in protected_paths}

    deleted = []
    for path in images:
        if path.resolve() not in keep_set:
            try:
                path.unlink()
                deleted.append(path)
            except OSError:
                continue
    return deleted
