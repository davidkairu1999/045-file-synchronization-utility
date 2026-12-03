"""Descriptor-anchored, no-follow paths and bounded regular-file hashing."""

import hashlib
import os
import stat
import unicodedata
from contextlib import contextmanager

from .models import Root, Snapshot, SyncError

DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
CHUNK_SIZE = 64 * 1024


def component(name: str):
    try:
        valid = (
            name not in ("", ".", "..")
            and len(name.encode("utf-8")) <= 255
            and not any(char in "/\\\x00" or ord(char) < 32 or ord(char) == 127 for char in name)
        )
    except UnicodeError:
        valid = False
    if not valid:
        raise SyncError("unsafe_path", "Unsafe filename or path component")


def folded(parts: tuple[str, ...]):
    return tuple(
        unicodedata.normalize("NFC", unicodedata.normalize("NFC", part).casefold())
        for part in parts
    )


@contextmanager
def open_root(path):
    text = os.fspath(path)
    if not isinstance(text, str) or not text or "\x00" in text:
        raise SyncError("unsafe_path", "A nonempty directory path is required")
    if not os.path.isabs(text):
        text = os.getcwd() + "/" + text
    parts = tuple(part for part in text.split("/") if part)
    if not parts or len(text.encode("utf-8", errors="surrogatepass")) > 4096:
        raise SyncError("unsafe_path", "Filesystem root and excessive root paths are unsupported")
    for part in parts:
        component(part)
    fd = os.open("/", DIRECTORY_FLAGS)
    try:
        ancestors = [Snapshot.from_stat(os.fstat(fd)).identity]
        for part in parts:
            before = os.stat(part, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISLNK(before.st_mode):
                raise SyncError("symlink", "Symlink components are rejected")
            next_fd = os.open(part, DIRECTORY_FLAGS, dir_fd=fd)
            try:
                opened = os.fstat(next_fd)
                if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                    raise SyncError("path_changed", "Directory changed while opening")
            except BaseException:
                os.close(next_fd)
                raise
            old_fd, fd = fd, next_fd
            os.close(old_fd)
            ancestors.append((opened.st_dev, opened.st_ino))
        yield fd, Root("/" + "/".join(parts), Snapshot.from_stat(os.fstat(fd))), tuple(ancestors)
    finally:
        os.close(fd)


@contextmanager
def open_parent(root_fd: int, parts: tuple[str, ...], expected: dict):
    if not parts:
        raise SyncError("unsafe_path", "A relative entry path is required")
    for part in parts:
        component(part)
    fd = os.dup(root_fd)
    try:
        for index, part in enumerate(parts[:-1], 1):
            next_fd = os.open(part, DIRECTORY_FLAGS, dir_fd=fd)
            try:
                snapshot = Snapshot.from_stat(os.fstat(next_fd))
                wanted = expected.get(parts[:index])
                if wanted is None or snapshot.identity != wanted.identity:
                    raise SyncError("path_changed", "Parent directory identity changed")
            except BaseException:
                os.close(next_fd)
                raise
            old_fd, fd = fd, next_fd
            os.close(old_fd)
        yield fd, parts[-1]
    finally:
        os.close(fd)


def read_chunk(fd: int, size: int):
    while True:
        try:
            return os.read(fd, size)
        except InterruptedError:
            continue


def hash_fd(fd: int, expected: Snapshot, maximum: int):
    before = Snapshot.from_stat(os.fstat(fd))
    if not stat.S_ISREG(before.mode) or before != expected:
        raise SyncError("source_changed", "Regular-file snapshot changed")
    digest = hashlib.sha256()
    total = 0
    while True:
        block = read_chunk(fd, min(CHUNK_SIZE, maximum - total + 1, expected.size - total + 1))
        if not block:
            break
        total += len(block)
        if total > maximum or total > expected.size:
            raise SyncError("source_changed", "File grew beyond its validated size")
        digest.update(block)
    if total != expected.size or Snapshot.from_stat(os.fstat(fd)) != expected:
        raise SyncError("source_changed", "File changed while hashing")
    return digest.hexdigest()


def hash_child(parent_fd: int, name: str, expected: Snapshot, maximum: int):
    fd = os.open(name, FILE_FLAGS, dir_fd=parent_fd)
    try:
        return hash_fd(fd, expected, maximum)
    finally:
        os.close(fd)
