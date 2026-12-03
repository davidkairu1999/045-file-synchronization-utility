# Project 045 — File Synchronization Utility

## Implemented scope

A Python 3.12 standard-library utility creates read-only, bounded one-way
synchronization plans and explicitly applies missing-only copies. It classifies
identical, missing, conflicting and unsupported entries, compares streaming
SHA-256 digests, creates missing directory scaffolding, and preserves existing
files. It never updates or deletes user data.

## Architecture and invariants

Frozen plans capture root identities, relative components, source/destination
snapshots and content hashes. Descriptor-relative traversal rejects symlinks,
unsafe paths, root overlap and Unicode/casefold collisions. Per-tree and
projected-destination quotas bound traversal and file sizes.

Application revalidates the plan, then copies through an exclusive same-directory
temporary file. Copied content and source stability are checked; the temporary
file is independently reread and hashed, fsynced, and published with an exclusive
hard link. Existing destinations cannot be overwritten by this publication
operation. Cleanup only removes a verified owned staging inode and attempts
both descriptor closes even when one reports failure.

Reports distinguish successful copies from conflicts and failures. Published
files remain intact after cleanup failure; unverifiable temporary ownership is
explicitly reported rather than risking deletion of a replacement entry.

## Verification

Local Python 3.12.2/macOS verification passed Ruff lint/format checks, 56 tests
with two explicit filesystem-capability skips out of 58 collected, dependency
consistency, source/wheel builds, fresh installed module/console CLI checks and
the actual synthetic demo. Statement coverage was 418/464 (90.09%); branch
coverage was 133/168 (79.17%), including real CLI subprocess execution.

The complete 39-package development lock was audited with zero known
vulnerabilities reported and no ignored findings. Runtime dependencies are
empty. No C sanitizer result is claimed for the Python application.

See [verification](verification.md), [structured results](verification.json),
[architecture](architecture.md), and [actual demo](demo.txt). Exact publication
SHA and matching successful Linux workflow results are established by the
release checkpoint, not inferred from local success.

## Limitations

The utility supports tested POSIX platforms and assumes one filesystem operator.
It does not eliminate every concurrent rename/link race or make the entire tree
transaction atomic. Partial failures can leave earlier successful copies,
created directories or explicitly reported retained staging entries. File fsync
alone does not prove directory-entry or physical power-loss durability.

No metadata mirroring, deletions, updates, watch mode, networking, bidirectional
merge, imported plans or baseline manifests are implemented. Limits prioritize
readability and bounded verification over large production workloads.

## Pending learning and independent challenge

Documentation review, personal walkthrough and independent change remain
pending. The reserved challenge is an explicitly opted-in three-way baseline
manifest for updating only unchanged previously synchronized destinations while
preserving conflicts. It is intentionally unimplemented.

## Evidence-based draft résumé bullet

Built a bounded Python 3.12 file synchronization utility with immutable plans,
streaming SHA-256 comparisons, descriptor-relative path validation and exclusive
missing-only publication; verified conflict preservation and failure cleanup
through injected faults, real CLI tests, measured branch coverage and isolated
wheel installation.

This draft records implemented behavior and observed verification; it does not
claim personal mastery, independent learning completion or production use.
