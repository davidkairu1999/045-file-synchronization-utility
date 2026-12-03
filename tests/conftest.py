"""All filesystem fixtures live inside canonical, pytest-owned scratch trees."""

from __future__ import annotations

import hashlib
import stat
from pathlib import Path

import pytest


@pytest.fixture
def roots(tmp_path: Path) -> tuple[Path, Path]:
    owned = tmp_path.resolve()
    source, destination = owned / "source", owned / "destination"
    source.mkdir()
    destination.mkdir()
    return source, destination


def snapshot(root: Path) -> dict[str, tuple[object, ...]]:
    """Record contents and mutation-relevant metadata without reading special files."""
    records: dict[str, tuple[object, ...]] = {}
    for path in [root, *sorted(root.rglob("*"))]:
        metadata = path.lstat()
        relative = "." if path == root else path.relative_to(root).as_posix()
        base: tuple[object, ...] = (
            stat.S_IFMT(metadata.st_mode),
            stat.S_IMODE(metadata.st_mode),
            metadata.st_mtime_ns,
        )
        if stat.S_ISREG(metadata.st_mode):
            records[relative] = (
                *base,
                metadata.st_size,
                hashlib.sha256(path.read_bytes()).hexdigest(),
            )
        elif stat.S_ISLNK(metadata.st_mode):
            records[relative] = (*base, path.readlink().as_posix())
        else:
            records[relative] = base
    return records
