"""Read-only bounded tree inventory and synchronization classification."""

import os
import stat

from .models import Entry, Limits, Plan, Snapshot, SyncError
from .paths import DIRECTORY_FLAGS, component, folded, hash_child, open_root


def _scan(fd, limits, budget, nodes, parts=()):
    names = []
    with os.scandir(fd) as listing:
        for item in listing:
            budget[0] += 1
            if budget[0] > limits.max_entries:
                raise SyncError("entry_limit", "Tree entry limit exceeded")
            component(item.name)
            names.append(item.name)
    for name in sorted(names):
        relative = (*parts, name)
        if len(relative) > limits.max_depth or len("/".join(relative).encode()) > 1024:
            raise SyncError("depth_limit", "Tree depth or relative path limit exceeded")
        snapshot = Snapshot.from_stat(os.stat(name, dir_fd=fd, follow_symlinks=False))
        if stat.S_ISLNK(snapshot.mode):
            raise SyncError("symlink", "Symlink entries are rejected")
        if stat.S_ISDIR(snapshot.mode):
            nodes[relative] = ("directory", snapshot, None)
            child = os.open(name, DIRECTORY_FLAGS, dir_fd=fd)
            try:
                if Snapshot.from_stat(os.fstat(child)).identity != snapshot.identity:
                    raise SyncError("path_changed", "Directory changed while scanning")
                _scan(child, limits, budget, nodes, relative)
            finally:
                os.close(child)
        elif stat.S_ISREG(snapshot.mode):
            if snapshot.size < 0 or snapshot.size > limits.max_file_bytes:
                raise SyncError("file_limit", "Individual file size limit exceeded")
            budget[1] += snapshot.size
            if budget[1] > limits.max_total_bytes:
                raise SyncError("total_limit", "Tree byte limit exceeded")
            digest = hash_child(fd, name, snapshot, limits.max_file_bytes)
            nodes[relative] = ("file", snapshot, digest)
        else:
            nodes[relative] = ("unsupported", snapshot, None)


def _plan_sync(source, destination, limits):
    """Inspect both existing roots without creating, updating or removing entries."""
    if not isinstance(limits, Limits):
        raise SyncError("invalid_limits", "Expected Limits")
    with open_root(source) as (source_fd, source_root, source_ancestors):
        with open_root(destination) as (destination_fd, destination_root, destination_ancestors):
            if (
                source_root.snapshot.identity in destination_ancestors
                or destination_root.snapshot.identity in source_ancestors
            ):
                raise SyncError("overlap", "Source and destination roots must not overlap")
            source_nodes, destination_nodes = {}, {}
            _scan(source_fd, limits, [0, 0], source_nodes)
            destination_budget = [0, 0]
            _scan(destination_fd, limits, destination_budget, destination_nodes)
            names = {}
            for parts in (*source_nodes, *destination_nodes):
                key = folded(parts)
                if key in names and names[key] != parts:
                    raise SyncError("name_collision", "Unicode/case-insensitive path collision")
                names[key] = parts
            entries = []
            for parts, (kind, snapshot, digest) in sorted(source_nodes.items()):
                other = destination_nodes.get(parts)
                status, reason = "missing", ""
                blocked = any(
                    prefix in destination_nodes and destination_nodes[prefix][0] != "directory"
                    for prefix in (parts[:index] for index in range(1, len(parts)))
                )
                if kind == "unsupported":
                    status, reason = "unsupported", "source_type"
                elif blocked:
                    status, reason = "conflict", "parent_not_directory"
                elif other is not None:
                    if other[0] == "unsupported":
                        status, reason = "unsupported", "destination_type"
                    elif kind != other[0]:
                        status, reason = "conflict", "type_mismatch"
                    elif kind == "directory" or digest == other[2]:
                        status = "identical"
                    else:
                        status, reason = "conflict", "content_differs"
                entries.append(
                    Entry(
                        parts, kind, status, snapshot, other[1] if other else None, digest, reason
                    )
                )
            additions = [entry for entry in entries if entry.status == "missing"]
            if destination_budget[0] + len(additions) > limits.max_entries:
                raise SyncError("entry_limit", "Projected destination entry limit exceeded")
            added_bytes = sum(entry.source.size for entry in additions if entry.kind == "file")
            if destination_budget[1] + added_bytes > limits.max_total_bytes:
                raise SyncError("total_limit", "Projected destination byte limit exceeded")
            return Plan(source_root, destination_root, tuple(entries), limits)


def plan_sync(source, destination, limits: Limits = Limits()):
    """Return a frozen read-only plan; limits apply to each tree and final destination."""
    try:
        return _plan_sync(source, destination, limits)
    except OSError as error:
        raise SyncError(
            "filesystem_error", "Unable to inspect a selected filesystem entry"
        ) from error
