"""Safety and planning behavior against owned, canonical scratch directories."""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import snapshot

from p100sync import Limits, SyncError, apply_plan, plan_sync


def test_plan_is_read_only_and_deterministic(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "missing").write_bytes(b"new")
    (source / "identical").write_bytes(b"same")
    (destination / "identical").write_bytes(b"same")
    (source / "conflict").write_bytes(b"source")
    (destination / "conflict").write_bytes(b"destination")
    (destination / "destination-only").write_bytes(b"preserve")
    before = snapshot(source), snapshot(destination)
    first, second = plan_sync(source, destination), plan_sync(source, destination)
    assert first.to_dict() == second.to_dict()
    assert (snapshot(source), snapshot(destination)) == before
    rows = {entry.path: entry for entry in first.entries}
    assert rows["missing"].status == "missing"
    assert rows["identical"].status == "identical"
    assert rows["conflict"].status == "conflict"
    assert rows["missing"].sha256 == hashlib.sha256(b"new").hexdigest()


def test_confirmation_required_preserves_trees(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "new").write_text("synthetic")
    plan = plan_sync(source, destination)
    before = snapshot(source), snapshot(destination)
    with pytest.raises(SyncError) as raised:
        apply_plan(plan, confirm_copy_missing=False)
    assert raised.value.code == "confirmation_required"
    assert (snapshot(source), snapshot(destination)) == before


def test_equal_size_different_contents_are_conflicting(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "file").write_bytes(b"aaaa")
    (destination / "file").write_bytes(b"bbbb")
    plan = plan_sync(source, destination)
    assert len(plan.entries) == 1
    assert plan.entries[0].status == "conflict"
    assert plan.entries[0].sha256 == hashlib.sha256(b"aaaa").hexdigest()
    before = snapshot(destination)
    report = apply_plan(plan, confirm_copy_missing=True)
    assert not report.ok
    assert snapshot(destination) == before


def test_nested_empty_and_binary_copy_then_noop(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "nested" / "empty-directory").mkdir(parents=True)
    (source / "empty-file").write_bytes(b"")
    payload = bytes(range(256)) * 1024
    (source / "nested" / "binary").write_bytes(payload)
    before_source = snapshot(source)
    report = apply_plan(plan_sync(source, destination), confirm_copy_missing=True)
    assert report.ok
    assert report.counts.get("copied", 0) == 2
    assert (destination / "nested" / "empty-directory").is_dir()
    assert (destination / "empty-file").read_bytes() == b""
    assert (destination / "nested" / "binary").read_bytes() == payload
    assert stat.S_IMODE((destination / "empty-file").stat().st_mode) == 0o600
    assert stat.S_IMODE((destination / "nested").stat().st_mode) == 0o700
    assert snapshot(source) == before_source
    before_destination = snapshot(destination)
    again = apply_plan(plan_sync(source, destination), confirm_copy_missing=True)
    assert again.ok
    assert again.counts.get("copied", 0) == 0
    assert again.counts.get("created_directory", 0) == 0
    assert snapshot(destination) == before_destination


def test_existing_conflicts_and_destination_only_files_survive(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "conflict").write_bytes(b"source")
    (destination / "conflict").write_bytes(b"original")
    (destination / "only-here").write_bytes(b"owned destination file")
    (source / "new").write_bytes(b"copy me")
    conflict_before = (destination / "conflict").stat().st_mtime_ns
    source_before = snapshot(source)
    report = apply_plan(plan_sync(source, destination), confirm_copy_missing=True)
    assert not report.ok
    assert report.counts.get("conflict", 0) >= 1
    assert (destination / "conflict").read_bytes() == b"original"
    assert (destination / "conflict").stat().st_mtime_ns == conflict_before
    assert (destination / "only-here").read_bytes() == b"owned destination file"
    assert (destination / "new").read_bytes() == b"copy me"
    assert snapshot(source) == source_before


def test_source_changed_after_plan_is_not_copied(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    file = source / "file"
    file.write_bytes(b"original")
    plan = plan_sync(source, destination)
    file.write_bytes(b"modified")
    report = apply_plan(plan, confirm_copy_missing=True)
    assert not report.ok
    assert report.counts.get("failed", 0) == 1
    assert not (destination / "file").exists()
    assert file.read_bytes() == b"modified"


def test_same_size_source_change_with_restored_mtime_is_detected(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    file = source / "file"
    file.write_bytes(b"original")
    original = file.stat()
    plan = plan_sync(source, destination)
    file.write_bytes(b"modified")
    os.utime(file, ns=(original.st_atime_ns, original.st_mtime_ns))
    report = apply_plan(plan, confirm_copy_missing=True)
    assert not report.ok
    assert report.counts.get("failed", 0) == 1
    assert not (destination / "file").exists()


def test_destination_created_after_plan_is_preserved(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "file").write_bytes(b"source")
    plan = plan_sync(source, destination)
    (destination / "file").write_bytes(b"arrived later")
    before = snapshot(destination)
    report = apply_plan(plan, confirm_copy_missing=True)
    assert not report.ok
    assert report.counts.get("conflict", 0) == 1
    assert snapshot(destination) == before


@pytest.mark.parametrize(
    "relationship", ["same", "source_contains_destination", "destination_contains_source"]
)
def test_overlapping_roots_rejected(roots: tuple[Path, Path], relationship: str) -> None:
    source, destination = roots
    if relationship == "same":
        destination = source
    elif relationship == "source_contains_destination":
        destination = source / "inside"
        destination.mkdir()
    else:
        source = destination / "inside"
        source.mkdir()
    with pytest.raises(SyncError):
        plan_sync(source, destination)


@pytest.mark.parametrize("side", ["source", "destination"])
def test_symlink_roots_and_ancestors_rejected(roots: tuple[Path, Path], side: str) -> None:
    source, destination = roots
    target = source if side == "source" else destination
    (target / "nested").mkdir()
    link = source.parent / "alias"
    link.symlink_to(target, target_is_directory=True)
    for unsafe in [link, link / "nested"]:
        with pytest.raises(SyncError):
            plan_sync(
                unsafe if side == "source" else source,
                unsafe if side == "destination" else destination,
            )


@pytest.mark.parametrize("side", ["source", "destination"])
def test_nested_symlinks_rejected(roots: tuple[Path, Path], side: str) -> None:
    source, destination = roots
    owned_target = source.parent / "owned-target"
    owned_target.write_bytes(b"synthetic")
    root = source if side == "source" else destination
    (root / "link").symlink_to(owned_target)
    before = snapshot(source), snapshot(destination)
    with pytest.raises(SyncError):
        plan_sync(source, destination)
    assert (snapshot(source), snapshot(destination)) == before


def test_symlink_introduced_after_plan_rejected(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "file").write_bytes(b"synthetic")
    plan = plan_sync(source, destination)
    owned_target = source.parent / "owned-target"
    owned_target.write_bytes(b"preserve")
    (destination / "link").symlink_to(owned_target)
    with pytest.raises(SyncError):
        apply_plan(plan, confirm_copy_missing=True)
    assert owned_target.read_bytes() == b"preserve"
    assert not (destination / "file").exists()


@pytest.mark.parametrize(
    "names", [("Report.txt", "report.txt"), ("caf\u00e9.txt", "cafe\u0301.txt")]
)
def test_casefold_and_nfc_collision_rejected(
    roots: tuple[Path, Path], names: tuple[str, str]
) -> None:
    source, destination = roots
    (source / names[0]).write_bytes(b"first")
    try:
        with (source / names[1]).open("xb") as stream:
            stream.write(b"second")
    except FileExistsError:
        pytest.skip(
            "This filesystem aliases the two names; a distinct collision fixture cannot be created"
        )
    with pytest.raises(SyncError):
        plan_sync(source, destination)


def test_cross_tree_case_variant_rejected(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "Report.txt").write_bytes(b"source")
    (destination / "report.txt").write_bytes(b"destination")
    with pytest.raises(SyncError):
        plan_sync(source, destination)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFO fixtures unavailable")
def test_fifo_is_unsupported_without_opening_it(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    os.mkfifo(source / "fifo")
    (source / "regular").write_bytes(b"copy")
    plan = plan_sync(source, destination)
    assert {entry.path: entry.status for entry in plan.entries}["fifo"] == "unsupported"
    report = apply_plan(plan, confirm_copy_missing=True)
    assert not report.ok
    assert report.counts.get("unsupported", 0) == 1
    assert (destination / "regular").read_bytes() == b"copy"
    assert not (destination / "fifo").exists()
    assert stat.S_ISFIFO((source / "fifo").lstat().st_mode)


@pytest.mark.parametrize("quota", ["entries", "depth", "file_bytes", "total_bytes"])
def test_quotas_reject_without_mutating(roots: tuple[Path, Path], quota: str) -> None:
    source, destination = roots
    if quota == "entries":
        for index in range(3):
            (source / str(index)).write_bytes(b"x")
        limits = Limits(max_entries=2)
    elif quota == "depth":
        (source / "nested").mkdir()
        (source / "nested" / "file").write_bytes(b"x")
        limits = Limits(max_depth=1)
    elif quota == "file_bytes":
        (source / "file").write_bytes(b"12345")
        limits = Limits(max_file_bytes=4)
    else:
        (source / "one").write_bytes(b"1234")
        (source / "two").write_bytes(b"5678")
        limits = Limits(max_file_bytes=4, max_total_bytes=6)
    before = snapshot(source), snapshot(destination)
    with pytest.raises(SyncError):
        plan_sync(source, destination, limits=limits)
    assert (snapshot(source), snapshot(destination)) == before


def test_zero_byte_quota_allows_only_empty_files(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "empty").write_bytes(b"")
    limits = Limits(max_file_bytes=0, max_total_bytes=0)
    report = apply_plan(plan_sync(source, destination, limits=limits), confirm_copy_missing=True)
    assert report.ok
    assert (destination / "empty").read_bytes() == b""


@pytest.mark.parametrize("parts", [("..", "escape"), ("/absolute",), ("folder/name",)])
def test_tampered_plan_paths_cannot_escape_roots(
    roots: tuple[Path, Path], parts: tuple[str, ...]
) -> None:
    source, destination = roots
    (source / "file").write_bytes(b"synthetic")
    plan = plan_sync(source, destination)
    forged = replace(plan, entries=(replace(plan.entries[0], parts=parts),))
    before = snapshot(source.parent)
    with pytest.raises(SyncError):
        apply_plan(forged, confirm_copy_missing=True)
    assert snapshot(source.parent) == before


def test_file_directory_conflict_is_preserved(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "name").write_bytes(b"file")
    (destination / "name").mkdir()
    (destination / "name" / "owned").write_bytes(b"preserve")
    before = snapshot(destination)
    report = apply_plan(plan_sync(source, destination), confirm_copy_missing=True)
    assert not report.ok
    assert report.counts.get("conflict", 0) == 1
    assert snapshot(destination) == before


def test_projected_destination_quota_rejected(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    for index in range(2):
        (source / f"new-{index}").write_bytes(b"new")
        (destination / f"existing-{index}").write_bytes(b"old")
    before = snapshot(source), snapshot(destination)
    with pytest.raises(SyncError):
        plan_sync(source, destination, limits=Limits(max_entries=3))
    assert (snapshot(source), snapshot(destination)) == before


def test_directory_tree_blocked_by_existing_file_is_preserved(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "name").mkdir()
    (source / "name" / "child").write_bytes(b"source child")
    (destination / "name").write_bytes(b"original destination file")
    before = snapshot(destination)
    report = apply_plan(plan_sync(source, destination), confirm_copy_missing=True)
    assert not report.ok
    assert report.counts.get("conflict", 0) >= 1
    assert snapshot(destination) == before
