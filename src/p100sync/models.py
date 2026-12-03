"""Immutable plans and deterministic reports; no filesystem operations."""

import os
from collections import Counter
from dataclasses import dataclass


class SyncError(Exception):
    """A stable error code plus a human-readable explanation."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Limits:
    max_entries: int = 1024
    max_depth: int = 16
    max_file_bytes: int = 8 * 1024 * 1024
    max_total_bytes: int = 32 * 1024 * 1024

    def __post_init__(self):
        caps = (1024, 16, 8 * 1024 * 1024, 32 * 1024 * 1024)
        values = (self.max_entries, self.max_depth, self.max_file_bytes, self.max_total_bytes)
        for index, (value, cap) in enumerate(zip(values, caps, strict=True)):
            if type(value) is not int or not (1 if index < 2 else 0) <= value <= cap:
                raise SyncError("invalid_limits", "Limits must stay within documented bounds")


@dataclass(frozen=True)
class Snapshot:
    device: int
    inode: int
    mode: int
    size: int
    mtime_ns: int
    ctime_ns: int

    @classmethod
    def from_stat(cls, value: os.stat_result):
        return cls(
            value.st_dev,
            value.st_ino,
            value.st_mode,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
        )

    @property
    def identity(self):
        return self.device, self.inode


@dataclass(frozen=True)
class Root:
    path: str
    snapshot: Snapshot


@dataclass(frozen=True)
class Entry:
    parts: tuple[str, ...]
    kind: str
    status: str
    source: Snapshot
    destination: Snapshot | None
    sha256: str | None = None
    reason: str = ""

    @property
    def path(self):
        return "/".join(self.parts)


@dataclass(frozen=True)
class Plan:
    source: Root
    destination: Root
    entries: tuple[Entry, ...]
    limits: Limits

    @property
    def counts(self):
        counts = Counter(entry.status for entry in self.entries)
        return {name: counts[name] for name in ("identical", "missing", "conflict", "unsupported")}

    def to_dict(self):
        return {
            "source": self.source.path,
            "destination": self.destination.path,
            "counts": self.counts,
            "entries": [
                {
                    "path": entry.path,
                    "kind": entry.kind,
                    "status": entry.status,
                    "size": entry.source.size,
                    "sha256": entry.sha256,
                    "reason": entry.reason,
                }
                for entry in self.entries
            ],
        }


@dataclass(frozen=True)
class Result:
    path: str
    status: str
    detail: str = ""


@dataclass(frozen=True)
class Report:
    entries: tuple[Result, ...]

    @property
    def counts(self):
        counts = Counter(entry.status for entry in self.entries)
        return {
            name: counts[name]
            for name in (
                "copied",
                "created_directory",
                "identical",
                "conflict",
                "unsupported",
                "failed",
            )
        }

    @property
    def ok(self):
        return all(
            entry.status not in ("conflict", "unsupported", "failed") for entry in self.entries
        )

    def to_dict(self):
        return {
            "ok": self.ok,
            "counts": self.counts,
            "entries": [
                {"path": item.path, "status": item.status, "detail": item.detail}
                for item in self.entries
            ],
        }
