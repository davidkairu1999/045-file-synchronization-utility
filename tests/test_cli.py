"""Run the real module or installed console script with bounded subprocesses."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import snapshot


def command() -> list[str]:
    installed = os.environ.get("P100_SYNC_BIN")
    return [installed] if installed else [sys.executable, "-m", "p100sync"]


def invoke(*arguments: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*command(), *(str(argument) for argument in arguments)],
        capture_output=True,
        text=True,
        timeout=5,
    )


def test_cli_plan_preserves_both_trees(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "file").write_bytes(b"synthetic")
    before = snapshot(source), snapshot(destination)
    result = invoke("plan", source, destination)
    assert result.returncode == 0, result.stderr
    document = json.loads(result.stdout)
    assert document["counts"]["missing"] == 1
    assert document["entries"][0]["path"] == "file"
    assert (snapshot(source), snapshot(destination)) == before


def test_cli_apply_requires_explicit_confirmation(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "file").write_bytes(b"synthetic")
    before = snapshot(source), snapshot(destination)
    result = invoke("apply", source, destination)
    assert result.returncode == 2
    assert result.stderr
    assert (snapshot(source), snapshot(destination)) == before


def test_cli_apply_and_repeat_noop(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "nested").mkdir()
    (source / "nested" / "file").write_bytes(b"owned")
    result = invoke("apply", source, destination, "--confirm-copy-missing")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["ok"] is True
    assert report["counts"]["copied"] == 1
    assert (destination / "nested" / "file").read_bytes() == b"owned"
    result = invoke("apply", source, destination, "--confirm-copy-missing")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["counts"]["copied"] == 0
    assert report["counts"]["created_directory"] == 0


def test_cli_conflict_exit_status_and_original_bytes(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    (source / "file").write_bytes(b"source")
    (destination / "file").write_bytes(b"original")
    before = snapshot(destination)
    planned = invoke("plan", source, destination)
    assert planned.returncode == 0, planned.stderr
    assert json.loads(planned.stdout)["counts"]["conflict"] == 1
    result = invoke("apply", source, destination, "--confirm-copy-missing")
    assert result.returncode == 1
    assert json.loads(result.stdout)["counts"]["conflict"] == 1
    assert snapshot(destination) == before


def test_cli_reports_are_deterministic(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    for name in ["zeta", "alpha", "middle"]:
        (source / name).write_text(name)
    first, second = invoke("plan", source, destination), invoke("plan", source, destination)
    assert first.returncode == second.returncode == 0
    assert first.stdout == second.stdout
    entries = json.loads(first.stdout)["entries"]
    assert [entry["path"] for entry in entries] == ["alpha", "middle", "zeta"]


@pytest.mark.parametrize(
    "kind", ["same_root", "missing_source", "missing_destination", "file_source"]
)
def test_cli_unsafe_roots_fail(roots: tuple[Path, Path], kind: str) -> None:
    source, destination = roots
    if kind == "same_root":
        destination = source
    elif kind == "missing_source":
        source = source / "absent"
    elif kind == "missing_destination":
        destination = destination / "absent"
    else:
        source = source / "file"
        source.write_bytes(b"owned")
    result = invoke("plan", source, destination)
    assert result.returncode == 2
    assert result.stderr


def test_cli_symlink_rejected(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    target = source.parent / "owned-target"
    target.write_bytes(b"synthetic")
    (source / "link").symlink_to(target)
    result = invoke("apply", source, destination, "--confirm-copy-missing")
    assert result.returncode == 2
    assert list(destination.iterdir()) == []
    assert target.read_bytes() == b"synthetic"


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX FIFO fixtures unavailable")
def test_cli_fifo_is_classified_without_blocking(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    os.mkfifo(source / "fifo")
    result = invoke("plan", source, destination)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["counts"]["unsupported"] == 1


def test_cli_help_and_unknown_command(roots: tuple[Path, Path]) -> None:
    source, destination = roots
    result = invoke("--help")
    assert result.returncode == 0
    assert "plan" in result.stdout and "apply" in result.stdout
    result = invoke("three-way", source, destination)
    assert result.returncode == 2
    assert result.stderr
