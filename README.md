# Project 045 — File Synchronization Utility

A Python 3.12 standard-library utility that plans and copies **only missing
files** from an explicitly selected source tree into an explicitly selected
destination tree. Existing files are preserved, differing files are reported as
conflicts, and nothing is deleted except an operation's own temporary staging
file. Both root directories must already exist.

## Install and verify

```sh
git clone https://github.com/davidkairu1999/045-file-synchronization-utility.git
cd 045-file-synchronization-utility
python3.12 -m venv .venv
PIP_CACHE_DIR="$PWD/build/pip-cache" .venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
make quality test consistency audit build installed-check demo
```

The runtime has no third-party dependencies. `requirements-dev.txt` pins the
complete development/build environment, including transitives. Linux CI uses
Python 3.12. Local macOS verification used Python 3.12.2. The implementation
requires POSIX descriptor-relative operations and no-follow flags; Windows is
not supported.

## Plan first, then explicitly apply

Use only owned source and destination trees. Substitute their actual paths:

```sh
.venv/bin/p100-sync plan /absolute/owned/source /absolute/owned/destination
.venv/bin/p100-sync apply /absolute/owned/source /absolute/owned/destination --confirm-copy-missing
```

The plan command creates no entries and changes no file contents. It streams
SHA-256 hashes; filesystem access times may change because files are read.
JSON reports sort entries by relative path. Apply without the explicit flag is
rejected. Existing identical files are skipped; conflicts and unsupported types
are preserved and reported. Missing directories, including empty directories,
are created with mode `0700`; missing regular files are published with mode
`0600` subject to the process umask. Permissions and timestamps are not copied.

Exit codes: `0` for a valid plan or an apply with no unresolved entries; `1` for
an apply reporting conflicts, unsupported entries or operational failures; `2`
for invalid arguments or a rejected safety check. Reports identify partial
success; successful copies are preserved if a later operation fails.

## Safety and bounds

- Reject symlinks in roots, ancestor components and either tree. Paths containing
  `.` or `..`, controls, backslashes, invalid Unicode or excessive components are
  rejected. On macOS, use physical paths when aliases such as `/tmp` are symlinks.
- Reject overlapping root identities and Unicode NFC/casefold name collisions
  within or across trees, including different spelling of the same relative name.
- Limit each tree to 1,024 entries, depth 16, 8 MiB per regular file and 32 MiB of
  regular-file bytes. Check projected destination limits before application.
  Library callers may lower these limits. Names allow at most 255 UTF-8 bytes;
  relative paths allow at most 1,024 bytes.
- Revalidate the plan and source snapshots, then copy through descriptor-relative
  operations. Open source files without following symlinks and check their types
  before reading. Special files are reported without opening them.
- Write an exclusive same-directory temporary file, verify its digest by
  rereading it, fsync it, and publish with an exclusive hard link. Publication
  never overwrites an existing path. Cleanup checks the temporary inode identity.

This is a **single-operator utility**, not protection against an adversary
concurrently renaming directories or replacing names between checks. Descriptor
anchoring narrows races but does not make the entire tree transaction atomic.
Partial failures can leave successfully copied files or newly created
directories; cleanup failure is explicitly reported. A file fsync does not
establish directory-entry or physical power-loss durability.

## Library API

```python
from p100sync import apply_plan, plan_sync

plan = plan_sync(source, destination)
print(plan.to_dict())
report = apply_plan(plan, confirm_copy_missing=True)
print(report.to_dict())
```

Plans are frozen objects containing root identities, relative paths, snapshots
and hashes. CLI apply creates and revalidates a fresh in-memory plan; there is no
untrusted plan-file importer or persistent baseline manifest.

## Documentation and learning

- [Architecture and invariants](docs/architecture.md)
- [Learning guide](docs/learning-guide.md)
- [Measured verification](docs/verification.md) and [structured evidence](docs/verification.json)
- [Actual synthetic demonstration](docs/demo.txt)
- [Project report](docs/project-report.md)

Documentation review, personal walkthrough and independent change remain
pending. The reserved three-way baseline update challenge is unimplemented.
