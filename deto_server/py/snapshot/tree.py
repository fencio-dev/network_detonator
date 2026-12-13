"""A Merkle tree of the project: one hash per file, folder and project.

A folder's hash is made from the names and hashes inside it, so two trees
with the same root hash hold the same files, and comparing them only has to
walk into the folders whose hashes differ.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


@dataclass
class Folder:
    """One folder of the tree.

    Attributes:
        files: File name to content hash.
        folders: Folder name to subfolder.
        digest: The folder's own hash.
    """

    files: dict[str, str] = field(default_factory=dict)
    folders: dict[str, Folder] = field(default_factory=dict)
    digest: str = ""


@dataclass
class Diff:
    """What changed between two trees.

    Attributes:
        written: Paths of files that are new or have new content.
        deleted: Paths of files, or whole folders, that are gone.
    """

    written: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)


def seal(folder: Folder) -> str:
    """Compute a folder's hash from what is inside it.

    Args:
        folder (Folder): The folder; its subfolders are sealed too.

    Returns:
        str: The hex digest, also stored on the folder.
    """
    digest = hashlib.sha256()
    for name in sorted(folder.folders):
        digest.update(f"d\0{name}\0{seal(folder.folders[name])}\0".encode())
    for name in sorted(folder.files):
        digest.update(f"f\0{name}\0{folder.files[name]}\0".encode())
    folder.digest = digest.hexdigest()
    return folder.digest


def build(hashes: dict[str, str]) -> Folder:
    """Build the tree of a set of files.

    Args:
        hashes (dict[str, str]): Relative path ("a/b.txt") to content hash.

    Returns:
        Folder: The root, sealed; its digest identifies the whole set.
    """
    root = Folder()
    for path, content in hashes.items():
        *parents, name = path.split("/")
        node = root
        for part in parents:
            node = node.folders.setdefault(part, Folder())
        node.files[name] = content
    seal(root)
    return root


def diff(old: Folder, new: Folder, prefix: str = "") -> Diff:
    """Find what differs, walking only into folders whose hashes differ.

    Args:
        old (Folder): The earlier tree, sealed.
        new (Folder): The later tree, sealed.
        prefix (str): The path of these folders, ending in "/" or empty.

    Returns:
        Diff: Files to write, and files or folders to delete.
    """
    out = Diff()
    if old.digest == new.digest:
        return out
    out.written += [prefix + name for name, content in new.files.items()
                    if old.files.get(name) != content]
    out.deleted += [prefix + name for name in old.files
                    if name not in new.files and name not in new.folders]
    out.deleted += [prefix + name for name in old.folders
                    if name not in new.folders and name not in new.files]
    for name, child in new.folders.items():
        below = diff(old.folders.get(name, Folder()), child,
                     prefix + name + "/")
        out.written += below.written
        out.deleted += below.deleted
    return out
