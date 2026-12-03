"""Explicit, revalidated copying with exclusive publication and owned cleanup."""

import hashlib
import os
import secrets
import stat

from .models import Plan, Report, Result, Snapshot, SyncError
from .paths import (
    CHUNK_SIZE,
    FILE_FLAGS,
    component,
    folded,
    hash_fd,
    open_parent,
    open_root,
    read_chunk,
)
from .planner import plan_sync


def _absent(parent: int, name: str, maximum: int):
    count = 0
    with os.scandir(parent) as listing:
        for item in listing:
            count += 1
            if count > maximum + 1:  # one owned staging file can be present
                raise SyncError("entry_limit", "Destination directory changed beyond its bound")
            if folded((item.name,)) == folded((name,)):
                raise SyncError("destination_appeared", "Destination name is already present")


def _verify_temporary(fd: int, expected_digest: str, expected_size: int, maximum: int):
    snapshot = Snapshot.from_stat(os.fstat(fd))
    os.lseek(fd, 0, os.SEEK_SET)
    if snapshot.size != expected_size or hash_fd(fd, snapshot, maximum) != expected_digest:
        raise SyncError("verification_failed", "Written temporary file failed digest verification")


def _cleanup_temporary(parent, name, temporary_fd, identity, source_fd, published):
    """Attempt every close, preserving uncertain ownership/publication outcomes."""
    failure = None
    if name is not None:
        if identity is None:
            try:
                identity = Snapshot.from_stat(os.fstat(temporary_fd)).identity
            except OSError:
                failure = SyncError(
                    "temporary_identity_unknown",
                    "Retained staging entry because its ownership could not be verified",
                )
        if identity is not None:
            try:
                try:
                    current = os.stat(name, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    current = None
                if current is not None:
                    if (current.st_dev, current.st_ino) != identity:
                        raise SyncError(
                            "temporary_changed", "Refusing to remove a replaced temporary entry"
                        )
                    os.unlink(name, dir_fd=parent)
            except (OSError, SyncError):
                code = "published_cleanup_failed" if published else "cleanup_failed"
                failure = SyncError(
                    code, "Owned temporary cleanup failed; published files are preserved"
                )
    for fd in (temporary_fd, source_fd):
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                if failure is None:
                    code = "published_cleanup_failed" if published else "cleanup_failed"
                    failure = SyncError(
                        code, "Descriptor close failed; publication state is preserved"
                    )
    if failure is not None:
        raise failure


def _copy_missing(source_parent: int, destination_parent: int, entry, limits):
    name = entry.parts[-1]
    source_fd = os.open(name, FILE_FLAGS, dir_fd=source_parent)
    temporary_fd, temporary_name, temporary_identity = None, None, None
    published = False
    try:
        if Snapshot.from_stat(os.fstat(source_fd)) != entry.source or not stat.S_ISREG(
            entry.source.mode
        ):
            raise SyncError("source_changed", "Source changed before copying")
        _absent(destination_parent, name, limits.max_entries)
        for _ in range(8):
            candidate = ".p100-sync-" + secrets.token_hex(16) + ".tmp"
            try:
                temporary_fd = os.open(
                    candidate,
                    os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                    0o600,
                    dir_fd=destination_parent,
                )
            except FileExistsError:
                continue
            temporary_name = candidate
            temporary_identity = Snapshot.from_stat(os.fstat(temporary_fd)).identity
            break
        if temporary_fd is None:
            raise SyncError("temporary_collision", "Could not create an exclusive temporary file")
        digest, total = hashlib.sha256(), 0
        while True:
            block = read_chunk(
                source_fd,
                min(CHUNK_SIZE, limits.max_file_bytes - total + 1, entry.source.size - total + 1),
            )
            if not block:
                break
            total += len(block)
            if total > limits.max_file_bytes or total > entry.source.size:
                raise SyncError("source_changed", "Source grew during copying")
            digest.update(block)
            remaining = memoryview(block)
            while remaining:
                try:
                    written = os.write(temporary_fd, remaining)
                except InterruptedError:
                    continue
                if written <= 0 or written > len(remaining):
                    raise SyncError("write_failed", "Temporary write did not make valid progress")
                remaining = remaining[written:]
        if (
            total != entry.source.size
            or digest.hexdigest() != entry.sha256
            or Snapshot.from_stat(os.fstat(source_fd)) != entry.source
        ):
            raise SyncError("source_changed", "Source content changed during copying")
        _verify_temporary(temporary_fd, entry.sha256, total, limits.max_file_bytes)
        os.fsync(temporary_fd)
        if Snapshot.from_stat(os.fstat(source_fd)) != entry.source:
            raise SyncError("source_changed", "Source changed before publication")
        staged = Snapshot.from_stat(
            os.stat(temporary_name, dir_fd=destination_parent, follow_symlinks=False)
        )
        if staged.identity != temporary_identity:
            raise SyncError("temporary_changed", "Temporary directory entry changed")
        _absent(destination_parent, name, limits.max_entries)
        os.link(
            temporary_name,
            name,
            src_dir_fd=destination_parent,
            dst_dir_fd=destination_parent,
            follow_symlinks=False,
        )
        published = True
    finally:
        _cleanup_temporary(
            destination_parent,
            temporary_name,
            temporary_fd,
            temporary_identity,
            source_fd,
            published,
        )


def apply_plan(plan: Plan, *, confirm_copy_missing: bool = False):
    """Apply only originally missing entries. Existing files are never replaced."""
    if confirm_copy_missing is not True:
        raise SyncError(
            "confirmation_required", "Explicit confirmation to copy missing files is required"
        )
    if not isinstance(plan, Plan) or len(plan.entries) > plan.limits.max_entries:
        raise SyncError("invalid_plan", "Invalid or excessive plan")
    seen = set()
    for entry in plan.entries:
        if not entry.parts or entry.parts in seen or len(entry.parts) > plan.limits.max_depth:
            raise SyncError("unsafe_path", "Invalid relative entry path")
        for part in entry.parts:
            component(part)
        seen.add(entry.parts)
    fresh = plan_sync(plan.source.path, plan.destination.path, limits=plan.limits)
    if (
        fresh.source.snapshot.identity != plan.source.snapshot.identity
        or fresh.destination.snapshot.identity != plan.destination.snapshot.identity
    ):
        raise SyncError("root_changed", "A selected root directory was replaced")
    current = {entry.parts: entry for entry in fresh.entries}
    source_directories = {
        entry.parts: entry.source for entry in fresh.entries if entry.kind == "directory"
    }
    destination_directories = {
        entry.parts: entry.destination
        for entry in fresh.entries
        if entry.destination is not None and stat.S_ISDIR(entry.destination.mode)
    }
    results = []
    with open_root(plan.source.path) as (source_fd, source_root, _):
        with open_root(plan.destination.path) as (destination_fd, destination_root, _):
            if (
                source_root.snapshot.identity != plan.source.snapshot.identity
                or destination_root.snapshot.identity != plan.destination.snapshot.identity
            ):
                raise SyncError("root_changed", "Root changed before application")
            for entry in plan.entries:
                now = current.get(entry.parts)
                if entry.status in ("conflict", "unsupported"):
                    results.append(Result(entry.path, entry.status, entry.reason))
                    continue
                if (
                    now is None
                    or now.kind != entry.kind
                    or now.source.identity != entry.source.identity
                    or (
                        entry.kind == "file"
                        and (now.source != entry.source or now.sha256 != entry.sha256)
                    )
                ):
                    results.append(Result(entry.path, "failed", "source_changed"))
                    continue
                if entry.status == "identical":
                    status = "identical" if now.status == "identical" else "conflict"
                    results.append(
                        Result(entry.path, status, "" if status == "identical" else "plan_changed")
                    )
                    continue
                if now.status != "missing":
                    results.append(Result(entry.path, "conflict", "destination_appeared"))
                    continue
                try:
                    with open_parent(destination_fd, entry.parts, destination_directories) as (
                        parent,
                        name,
                    ):
                        if entry.kind == "directory":
                            _absent(parent, name, plan.limits.max_entries)
                            os.mkdir(name, 0o700, dir_fd=parent)
                            created = Snapshot.from_stat(
                                os.stat(name, dir_fd=parent, follow_symlinks=False)
                            )
                            if not stat.S_ISDIR(created.mode):
                                raise SyncError("path_changed", "New directory was replaced")
                            destination_directories[entry.parts] = created
                            results.append(Result(entry.path, "created_directory"))
                        elif entry.kind == "file":
                            with open_parent(source_fd, entry.parts, source_directories) as (
                                source_parent,
                                _,
                            ):
                                _copy_missing(source_parent, parent, entry, plan.limits)
                            results.append(Result(entry.path, "copied"))
                        else:
                            raise SyncError("invalid_plan", "Unsupported planned entry kind")
                except FileExistsError:
                    results.append(Result(entry.path, "conflict", "destination_appeared"))
                except SyncError as error:
                    status = "conflict" if error.code == "destination_appeared" else "failed"
                    results.append(Result(entry.path, status, error.code))
                except OSError:
                    results.append(Result(entry.path, "failed", "filesystem_error"))
    return Report(tuple(results))
