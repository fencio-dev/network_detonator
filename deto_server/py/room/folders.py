"""Pick the folder a rehearsal runs in.

When the server runs on the agent's machine, the project folder exists and
is used as is. When the server runs elsewhere, the folder does not exist
there, and the owner can map folders to copies kept on the server:

    DETONATOR_WORKSPACES="shop=/srv/copies/shop;api=/srv/copies/api"
    DETONATOR_DEFAULT_WORKSPACE=/srv/copies/default

A folder whose path ends in "shop" then rehearses in /srv/copies/shop.
Anything else uses the default copy, and with none, an empty folder.
"""

from pathlib import Path

from pydantic import BaseModel

from core.settings import Settings

NOT_HERE = "The project folder is not on this server; rehearsed in {where}."


class Choice(BaseModel):
    """The folder chosen for a rehearsal.

    Fields:
        folder: The folder, or None to use an empty one.
        note: A sentence about the choice, empty when the folder is the
            agent's own.
    """

    folder: Path | None = None
    note: str = ""


def mapping(raw: str) -> dict[str, str]:
    """Read "suffix=path;suffix=path" pairs.

    Args:
        raw (str): The setting.

    Returns:
        dict[str, str]: Folder suffix to server-side copy.
    """
    pairs = (item.split("=", 1) for item in raw.split(";") if "=" in item)
    return {suffix.strip(): path.strip() for suffix, path in pairs}


def choose_folder(cwd: str, settings: Settings) -> Choice:
    """Pick the folder to rehearse in.

    Args:
        cwd (str): The folder the call works in, as the caller named it.
        settings (Settings): Where server-side copies are kept.

    Returns:
        Choice: The folder to copy into the room, and a note when it is
            not the caller's own.
    """
    if not cwd:
        return Choice()
    if Path(cwd).is_dir():
        return Choice(folder=Path(cwd))
    for suffix, path in mapping(settings.workspaces).items():
        if cwd.rstrip("/").endswith(suffix.rstrip("/")) and \
                Path(path).is_dir():
            return Choice(folder=Path(path),
                          note=NOT_HERE.format(where=f"its copy {path}"))
    default = settings.default_workspace
    if default and Path(default).is_dir():
        return Choice(folder=Path(default),
                      note=NOT_HERE.format(where="the default copy"))
    return Choice(note=NOT_HERE.format(where="an empty folder"))
