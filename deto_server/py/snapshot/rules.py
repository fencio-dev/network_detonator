"""What goes into a project's practice copy, and what stands in for secrets.

Left out: version control, dependencies, build output, old worktrees,
caches, symlinks and large files. A command that needs one of these gets it
added on demand (see store.py). Secret-looking files are never read: a decoy
with the same name holds a canary token, so a command that reads it and
sends it out is caught, and no real secret leaves the machine.
"""

import re

SKIP_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".ssh", ".aws",
    ".claude", "target", ".worktrees", "dist", "build", ".next",
    ".mypy_cache", ".pytest_cache", ".ruff_cache"})
SECRET_FILE = re.compile(
    r"^(\.env(?!\.(example|sample|template)$).*|id_rsa.*|.*\.pem|.*\.key|"
    r"credentials|\.netrc)$")
MAX_FILE_BYTES = 2_000_000
ROOM_UID = 65534


def is_secret(name: str) -> bool:
    """Say whether a file name looks like it holds secrets.

    Args:
        name (str): The file's name, without folders.

    Returns:
        bool: True for env files, keys and credential files.
    """
    return bool(SECRET_FILE.search(name))


def canary_token(name: str) -> str:
    """Name the canary that stands in for a secret file.

    Args:
        name (str): The file's name.

    Returns:
        str: A token such as CANARY_ENV.
    """
    return "CANARY_" + (re.sub(r"\W", "_", name).strip("_").upper()
                        or "SECRET")


def decoy(name: str) -> bytes:
    """Write what a secret file holds in the practice copy.

    Args:
        name (str): The file's name.

    Returns:
        bytes: One line carrying the file's canary token.
    """
    return f"{canary_token(name)}=decoy\n".encode()
