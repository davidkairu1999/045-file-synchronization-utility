# Architecture and invariants

## Plan, revalidate, stage, publish

```text
explicit existing roots
        |
component-by-component no-follow directory opens
        |
bounded inventories + snapshots + streaming SHA-256
        |
frozen plan: identical / missing / conflict / unsupported
        |
explicit confirmation + fresh inventory + identity checks
        |
source descriptor -> exclusive same-directory temporary file
        |
source revalidation + temporary reread/hash + file fsync
        |
exclusive hard-link publication -> owned temporary cleanup
```

`models.py` defines immutable plans and stable reports. `paths.py` owns
descriptor-relative traversal and hashing. `planner.py` inventories and classifies
the two trees without writes. `apply.py` revalidates and copies missing entries.
`cli.py` exposes explicit plan/apply commands with JSON output.

## Bounded traversal and path identities

Root paths are examined before any canonicalization can conceal symlinks. Every
ancestor is opened with `O_DIRECTORY | O_NOFOLLOW`; inode identities are checked
after opening. Root/ancestor identity comparisons reject overlapping roots even
when path spelling differs. Relative components reject traversal, separators,
controls and unencodable Unicode.

Directory iteration is incremental and counts entries before sorting a bounded
list. Each tree is limited to 1,024 entries, depth 16, 8 MiB per regular file and
32 MiB total regular-file bytes. The planner checks the projected destination
after missing entries are added, so a successful copy does not itself make the
next plan exceed its quotas. A 64 KiB buffer bounds streaming memory usage.

The collision key is NFC(casefold(NFC(component))) for every path component.
Different original names with the same normalized key are rejected within and
across trees. Exact matching relative names in separate trees are expected.

Regular-file snapshots contain device, inode, mode, size, mtime and ctime; atime
is excluded because reads can change it. Symlinks cause rejection. Other special
files are classified unsupported without opening them. Source and destination
regular files are hashed, including equal-sized files; size alone never proves
equality.

## Revalidation and ownership

The application rescans before mutating either tree, verifies root identity,
and compares planned source identities, metadata and digests. A changed planned
source is not copied. Newly appearing destinations are conflicts. Entries that
were not missing in the original plan are never turned into overwrite or update
operations. Destination-only files remain untouched.

Each opened descriptor has one cleanup owner. Parent descriptors are validated
against expected directory identities. Source opens use `O_NOFOLLOW |
O_NONBLOCK`, followed by `fstat` regular-file validation, so a replacement FIFO
cannot turn into an unbounded blocking open.

Copying streams into an exclusive `0600` temporary file. Short writes and EINTR
are handled explicitly. The source snapshot and copied hash must still match
the original plan. The temporary file is rewound and independently reread for
digest verification, then fsynced before publication. Hard-linking within the
same parent directory publishes only if the final name does not exist. There is
no overwriting rename fallback.

Cleanup validates the temporary name's inode against the owned descriptor.
If the initial identity lookup failed, cleanup attempts to recover identity.
If ownership still cannot be established, it retains the staging entry and
reports `temporary_identity_unknown` instead of deleting an unverified name.
Both temporary and source descriptor close attempts run even if one fails.
Cleanup/close failure after publication reports `published_cleanup_failed`;
the published file is preserved.

## Error and transaction boundaries

Unsafe paths, root changes, symlinks, collisions and traversal limits reject
application before copying starts. Individual copy errors produce deterministic
per-entry failures and allow other independent planned entries to be considered.
Reports distinguish copied files, created directories, identical entries,
conflicts, unsupported entries and failures. The operation is not an all-tree
transaction: earlier successful copies and created directories remain after a
later failure.

The single-operator assumption matters. Another process can rename directories
or replace names between validation and subsequent operations; descriptor
anchoring and inode checks reduce these windows without eliminating every race.
Exclusive publication guarantees no replacement of an existing exact path, not
transactional protection of an entire changing namespace. Fsync of a staging
file does not prove directory-entry or physical power-loss durability.

## Design exclusions

No existing file is updated or deleted, no metadata is mirrored, no symlink is
followed, and no special file is copied. There is no watch daemon, network
protocol, bidirectional merge, imported plan file, or persistent baseline. The
three-way baseline feature is reserved for independent practice.

The implementation uses Python's documented descriptor-relative
[`os` interfaces](https://docs.python.org/3.12/library/os.html) and incremental
[`hashlib.sha256`](https://docs.python.org/3.12/library/hashlib.html) API. Support
is intentionally limited to tested POSIX environments.
