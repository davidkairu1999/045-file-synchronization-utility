"""Inject faults only while copying test-owned files; preserve every prior file."""

from __future__ import annotations

import errno
import importlib
import os
from pathlib import Path

import pytest

from p100sync import apply_plan, plan_sync

apply_module = importlib.import_module("p100sync.apply")


def prepare(roots: tuple[Path, Path]):
    source, destination = roots
    payload = bytes(range(256)) * 2048
    (source / "file").write_bytes(payload)
    (destination / "sentinel").write_bytes(b"existing destination")
    return source, destination, payload, plan_sync(source, destination)


def assert_failed_cleanly(report, source: Path, destination: Path, payload: bytes) -> None:
    assert not report.ok
    assert report.counts.get("failed", 0) == 1
    assert not (destination / "file").exists()
    assert (source / "file").read_bytes() == payload
    assert (destination / "sentinel").read_bytes() == b"existing destination"
    assert list(destination.rglob(".p100-sync-*.tmp")) == []


def test_partial_writes_are_retried(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, destination, payload, plan = prepare(roots)
    original_write = os.write
    writes = 0

    def short_write(fd: int, data: bytes) -> int:
        nonlocal writes
        writes += 1
        return original_write(fd, data[:97])

    with monkeypatch.context() as patch:
        patch.setattr(apply_module.os, "write", short_write)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert report.ok
    assert writes > 1
    assert (destination / "file").read_bytes() == payload
    assert (source / "file").read_bytes() == payload


def test_interrupted_write_is_retried(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _source, destination, payload, plan = prepare(roots)
    original_write = os.write
    interrupted = False

    def interrupt_once(fd: int, data: bytes) -> int:
        nonlocal interrupted
        if not interrupted:
            interrupted = True
            raise InterruptedError(errno.EINTR, "injected interrupted write")
        return original_write(fd, data)

    with monkeypatch.context() as patch:
        patch.setattr(apply_module.os, "write", interrupt_once)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert report.ok
    assert interrupted
    assert (destination / "file").read_bytes() == payload


@pytest.mark.parametrize("outcome", ["error", "zero"])
def test_write_failures_cleanup_temp(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    source, destination, payload, plan = prepare(roots)
    original_write = os.write
    calls = 0

    def failing_write(fd: int, data: bytes) -> int:
        nonlocal calls
        calls += 1
        if calls == 1:
            return original_write(fd, data[:16])
        if outcome == "zero":
            return 0
        raise OSError(errno.ENOSPC, "injected full scratch filesystem")

    with monkeypatch.context() as patch:
        patch.setattr(apply_module.os, "write", failing_write)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert calls >= 2
    assert_failed_cleanly(report, source, destination, payload)


def test_corrupted_temp_write_fails_hash_verification(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, destination, payload, plan = prepare(roots)
    original_write = os.write

    def corrupt_write(fd: int, data: bytes) -> int:
        changed = bytes([data[0] ^ 1]) + bytes(data[1:])
        return original_write(fd, changed)

    with monkeypatch.context() as patch:
        patch.setattr(apply_module.os, "write", corrupt_write)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert_failed_cleanly(report, source, destination, payload)


def test_file_fsync_failure_prevents_publication(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, destination, payload, plan = prepare(roots)

    def fail_fsync(_fd: int) -> None:
        raise OSError(errno.EIO, "injected file fsync failure")

    with monkeypatch.context() as patch:
        patch.setattr(apply_module.os, "fsync", fail_fsync)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert_failed_cleanly(report, source, destination, payload)


@pytest.mark.parametrize("error", [errno.EIO, errno.EOPNOTSUPP])
def test_link_publication_failure_cleans_temp(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, error: int
) -> None:
    source, destination, payload, plan = prepare(roots)

    def fail_link(*_args, **_kwargs) -> None:
        raise OSError(error, "injected exclusive-link publication failure")

    with monkeypatch.context() as patch:
        patch.setattr(apply_module.os, "link", fail_link)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert_failed_cleanly(report, source, destination, payload)


def test_destination_appears_immediately_before_publication(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, destination, payload, plan = prepare(roots)
    original_link = os.link
    raced = False

    def competing_link(*args, **kwargs) -> None:
        nonlocal raced
        if not raced:
            raced = True
            with (destination / "file").open("xb") as stream:
                stream.write(b"competing owned writer")
        original_link(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(apply_module.os, "link", competing_link)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert raced and not report.ok
    assert report.counts.get("conflict", 0) + report.counts.get("failed", 0) == 1
    assert (destination / "file").read_bytes() == b"competing owned writer"
    assert (source / "file").read_bytes() == payload
    assert (destination / "sentinel").read_bytes() == b"existing destination"
    assert list(destination.rglob(".p100-sync-*.tmp")) == []


def test_source_read_failure_during_copy_cleans_temp(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, destination, payload, plan = prepare(roots)
    original_copy = apply_module._copy_missing
    original_read = os.read
    reads = 0

    def failing_read(fd: int, length: int) -> bytes:
        nonlocal reads
        reads += 1
        if reads == 1:
            return original_read(fd, min(length, 16))
        raise OSError(errno.EIO, "injected source read failure")

    def copy_with_read_failure(*args, **kwargs):
        with monkeypatch.context() as inner:
            inner.setattr(apply_module.os, "read", failing_read)
            return original_copy(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(apply_module, "_copy_missing", copy_with_read_failure)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert reads >= 2
    assert_failed_cleanly(report, source, destination, payload)


def test_temporary_hash_read_failure_cleans_temp(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, destination, payload, plan = prepare(roots)

    def fail_verification(*_args, **_kwargs):
        raise OSError(errno.EIO, "injected temporary-file hash read failure")

    with monkeypatch.context() as patch:
        patch.setattr(apply_module, "_verify_temporary", fail_verification)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert_failed_cleanly(report, source, destination, payload)


@pytest.mark.parametrize("persistent", [False, True])
def test_temporary_identity_failure_preserves_ownership_rules(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, persistent: bool
) -> None:
    source, destination, payload, plan = prepare(roots)
    original_copy = apply_module._copy_missing
    original_open, original_fstat = os.open, os.fstat
    temporary_fd: int | None = None
    failures = 0

    def track_open(path, flags, *args, **kwargs):
        nonlocal temporary_fd
        descriptor = original_open(path, flags, *args, **kwargs)
        if str(path).startswith(".p100-sync-") and flags & os.O_CREAT:
            temporary_fd = descriptor
        return descriptor

    def failing_temporary_stat(descriptor: int):
        nonlocal failures
        if descriptor == temporary_fd and (persistent or failures == 0):
            failures += 1
            raise OSError(errno.EIO, "injected staging identity failure")
        return original_fstat(descriptor)

    def copy_with_identity_failure(*args, **kwargs):
        with monkeypatch.context() as inner:
            inner.setattr(apply_module.os, "open", track_open)
            inner.setattr(apply_module.os, "fstat", failing_temporary_stat)
            return original_copy(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(apply_module, "_copy_missing", copy_with_identity_failure)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert temporary_fd is not None and failures >= 1
    assert not report.ok and report.counts["failed"] == 1
    assert not (destination / "file").exists()
    assert (source / "file").read_bytes() == payload
    assert (destination / "sentinel").read_bytes() == b"existing destination"
    leftovers = list(destination.glob(".p100-sync-*.tmp"))
    if persistent:
        assert len(leftovers) == 1
        assert report.entries[0].detail == "temporary_identity_unknown"
    else:
        assert leftovers == []


def test_close_failure_after_publication_still_closes_source(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, destination, payload, plan = prepare(roots)
    original_copy = apply_module._copy_missing
    original_open, original_close = os.open, os.close
    descriptors: dict[str, int] = {}
    closed: list[int] = []
    injected = False

    def track_open(path, flags, *args, **kwargs):
        descriptor = original_open(path, flags, *args, **kwargs)
        if str(path).startswith(".p100-sync-") and flags & os.O_CREAT:
            descriptors["temporary"] = descriptor
        elif str(path) == "file" and not flags & os.O_CREAT:
            descriptors["source"] = descriptor
        return descriptor

    def fail_after_actual_close(descriptor: int) -> None:
        nonlocal injected
        original_close(descriptor)
        closed.append(descriptor)
        if descriptor == descriptors.get("temporary") and not injected:
            injected = True
            raise OSError(errno.EIO, "injected close error after descriptor release")

    def copy_with_close_failure(*args, **kwargs):
        with monkeypatch.context() as inner:
            inner.setattr(apply_module.os, "open", track_open)
            inner.setattr(apply_module.os, "close", fail_after_actual_close)
            return original_copy(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(apply_module, "_copy_missing", copy_with_close_failure)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert injected
    assert descriptors["temporary"] in closed
    assert descriptors["source"] in closed
    assert not report.ok and report.counts["failed"] == 1
    assert report.entries[0].detail == "published_cleanup_failed"
    assert (destination / "file").read_bytes() == payload
    assert (source / "file").read_bytes() == payload
    assert (destination / "sentinel").read_bytes() == b"existing destination"
    assert list(destination.glob(".p100-sync-*.tmp")) == []


def test_unlink_failure_after_publication_preserves_both_owned_links(
    roots: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    source, destination, payload, plan = prepare(roots)
    original_unlink = os.unlink

    def fail_temporary_unlink(path, *args, **kwargs):
        if str(path).startswith(".p100-sync-"):
            raise OSError(errno.EACCES, "injected staging cleanup failure")
        return original_unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(apply_module.os, "unlink", fail_temporary_unlink)
        report = apply_plan(plan, confirm_copy_missing=True)
    assert not report.ok and report.counts["failed"] == 1
    assert report.entries[0].detail == "published_cleanup_failed"
    assert (destination / "file").read_bytes() == payload
    assert (source / "file").read_bytes() == payload
    assert (destination / "sentinel").read_bytes() == b"existing destination"
    leftovers = list(destination.glob(".p100-sync-*.tmp"))
    assert len(leftovers) == 1
    assert leftovers[0].stat().st_ino == (destination / "file").stat().st_ino
