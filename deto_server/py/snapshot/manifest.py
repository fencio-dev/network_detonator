"""What was in a project when its practice copy was last brought up to date.

Reading every file to see what changed would be slow, so each file's size
and timestamps are kept beside its hash: only a file whose size or times
moved is read and hashed again. The change time is set by the operating
system on every write, so a change cannot hide behind a preserved
modification time.
"""

import hashlib
import os
import stat
import time
from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel, Field

from snapshot import rules

DECOY_HASH = "decoy"
SCAN_LIMIT_S = 30.0


class TooLarge(Exception):
    """The folder is too big to keep a practice copy of."""


class Limits(BaseModel):
    """How big a project may be.

    Fields:
        files: The most files to include.
        bytes: The most bytes to include.
    """

    files: int = 100_000
    bytes: int = 2_000_000_000


class FileState(BaseModel):
    """One file as last seen.

    Fields:
        size: Its length in bytes.
        mtime_ns: When its content last changed.
        ctime_ns: When the system last changed the file.
        executable: Whether it may be run.
        hash: SHA-256 of its content, with ":x" when executable; "decoy"
            for secret files.
    """

    size: int
    mtime_ns: int
    ctime_ns: int
    executable: bool = False
    hash: str = ""

    def same_as(self, other: "FileState") -> bool:
        """Say whether the file looks untouched since it was hashed.

        Args:
            other (FileState): How it looks now.

        Returns:
            bool: True when size and both times are unchanged.
        """
        return (self.size, self.mtime_ns, self.ctime_ns) == (
            other.size, other.mtime_ns, other.ctime_ns)


class Manifest(BaseModel):
    """A project's practice copy, as it is stored in Docker.

    Fields:
        root_dir: The project folder.
        files: Relative path to file state.
        pinned: Left-out files that were added because a command needed
            them; they are kept up to date like any other.
        root_hash: The Merkle root of the files.
        layers: Layer ids, the oldest first.
        garbage: Layers replaced by a merge, removed at the next one.
        used_at: When the copy was last used, in epoch seconds.
    """

    root_dir: str
    files: dict[str, FileState] = Field(default_factory=dict)
    pinned: list[str] = Field(default_factory=list)
    root_hash: str = ""
    layers: list[str] = Field(default_factory=list)
    garbage: list[str] = Field(default_factory=list)
    used_at: float = 0.0

    def save(self, file: Path) -> None:
        """Write the manifest so that a crash leaves the old one intact.

        Args:
            file (Path): Where to write.

        Returns:
            None.
        """
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        part = file.with_suffix(".part")
        part.write_text(self.model_dump_json())
        part.chmod(0o600)
        part.replace(file)


def state_of(path: str) -> FileState | None:
    """Look at one file without reading it.

    Args:
        path (str): The file.

    Returns:
        FileState | None: Its state without a hash, or None when it is not
            a regular file.
    """
    try:
        info = os.lstat(path)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return FileState(size=info.st_size, mtime_ns=info.st_mtime_ns,
                     ctime_ns=info.st_ctime_ns,
                     executable=bool(info.st_mode & stat.S_IXUSR))


def scan(root: Path, pinned: Iterable[str],
         limits: Limits) -> dict[str, FileState]:
    """List the files that belong in the practice copy.

    Args:
        root (Path): The project folder.
        pinned (Iterable[str]): Left-out files to include all the same.
        limits (Limits): How big the project may be.

    Returns:
        dict[str, FileState]: Relative path to state, without hashes.

    Raises:
        TooLarge: When the project is over the limits or takes too long to
            walk.
    """
    found: dict[str, FileState] = {}
    total = 0
    prefix = len(os.path.join(root, ""))  # relpath is slow over many files
    started = time.monotonic()
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in rules.SKIP_DIRS
                   and not os.path.islink(os.path.join(base, d))]
        for name in names:
            path = os.path.join(base, name)
            state = state_of(path)
            if state is None or state.size > rules.MAX_FILE_BYTES:
                continue
            found[path[prefix:].replace(os.sep, "/")] = state
            total += state.size
        if len(found) > limits.files or total > limits.bytes:
            raise TooLarge(f"over {limits.files} files or "
                           f"{limits.bytes // 10**6} MB")
        if time.monotonic() - started > SCAN_LIMIT_S:
            raise TooLarge(f"took over {SCAN_LIMIT_S:.0f} s to list")
    for relative in pinned:
        state = state_of(os.path.join(root, relative))
        if state is not None:
            found[relative] = state
    return found


def read(root: Path, relative: str) -> bytes:
    """Read a file for the copy; a secret file is never opened.

    Args:
        root (Path): The project folder.
        relative (str): The file.

    Returns:
        bytes: Its content, or a decoy for a secret file.
    """
    name = relative.rsplit("/", 1)[-1]
    if rules.is_secret(name):
        return rules.decoy(name)
    return (root / relative).read_bytes()


def hash_of(relative: str, content: bytes, executable: bool) -> str:
    """Hash a file's content as the tree records it.

    Args:
        relative (str): The file.
        content (bytes): What goes into the copy.
        executable (bool): Whether the file may be run; a change to that
            alone must reach the copy too.

    Returns:
        str: SHA-256 (with ":x" when executable), or "decoy" for a secret
            file.
    """
    if rules.is_secret(relative.rsplit("/", 1)[-1]):
        return DECOY_HASH
    digest = hashlib.sha256(content).hexdigest()
    return digest + ":x" if executable else digest
