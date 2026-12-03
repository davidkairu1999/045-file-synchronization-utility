"""Capture a real missing-only synchronization demo in canonical owned scratch trees."""

import json
import tempfile
from pathlib import Path

from test_cli import invoke

print("Actual CLI execution; owned root paths are abbreviated and root/ok JSON fields omitted.")

with tempfile.TemporaryDirectory(prefix="p100-sync-demo-") as temporary:
    owned = Path(temporary).resolve()
    source, destination = owned / "source", owned / "destination"
    source.mkdir()
    destination.mkdir()
    (source / "new.txt").write_bytes(b"synthetic new file\n")
    (source / "conflict.txt").write_bytes(b"different source\n")
    (destination / "conflict.txt").write_bytes(b"preserved destination\n")
    for arguments in [
        ("plan", source, destination),
        ("apply", source, destination, "--confirm-copy-missing"),
        ("plan", source, destination),
    ]:
        print(
            "$ p100-sync",
            arguments[0],
            "<owned-source> <owned-destination>",
            *(("--confirm-copy-missing",) if arguments[0] == "apply" else ()),
        )
        result = invoke(*arguments)
        if result.returncode not in (0, 1):
            raise RuntimeError(result.stderr)
        document = json.loads(result.stdout)
        print(
            json.dumps(
                {"counts": document["counts"], "entries": document["entries"]},
                indent=2,
                sort_keys=True,
            )
        )
        print(f"exit status: {result.returncode}")
    print("conflict preserved:", (destination / "conflict.txt").read_text().strip())
