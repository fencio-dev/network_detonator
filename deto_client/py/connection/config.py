"""Where the detonator server is and where the client keeps small files.

The address and token come from the environment first, then from
~/.detonator/config.json (written by the installer), then defaults.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from connection.models import Json

DEFAULT_URL = "http://127.0.0.1:8800"
DEFAULT_TIMEOUT_S = 20


@dataclass(frozen=True)
class Config:
    """The client's settings.

    Attributes:
        home: The folder for the spool and other small files.
        url: The server's address.
        token: The bearer token the server expects; empty for none.
        timeout_s: Seconds to wait for a verdict.
    """

    home: Path
    url: str
    token: str
    timeout_s: int


def home_dir(env: Mapping[str, str] | None = None) -> Path:
    """Give the folder where the client keeps its small files.

    Args:
        env (Mapping[str, str] | None): The environment; the process's own
            when None.

    Returns:
        Path: DETONATOR_HOME if set, otherwise ~/.detonator.
    """
    env = os.environ if env is None else env
    return Path(env.get("DETONATOR_HOME") or Path.home() / ".detonator")


def read_saved(home: Path) -> Json:
    """Read the settings saved by the installer.

    Args:
        home (Path): The client's folder.

    Returns:
        Json: The saved settings; empty when there are none.
    """
    try:
        saved: Json = json.loads((home / "config.json").read_text())
        return saved
    except (OSError, ValueError):
        return {}


def load_config(env: Mapping[str, str] | None = None) -> Config:
    """Work out the client's settings.

    Args:
        env (Mapping[str, str] | None): The environment; the process's own
            when None.

    Returns:
        Config: The settings.
    """
    env = os.environ if env is None else env
    home = home_dir(env)
    saved = read_saved(home)
    url = env.get("DETONATOR_URL") or saved.get("url") or DEFAULT_URL
    seconds = (env.get("DETONATOR_TIMEOUT_S") or saved.get("timeout_s")
               or DEFAULT_TIMEOUT_S)
    return Config(home=home, url=str(url).rstrip("/"),
                  token=env.get("DETONATOR_TOKEN") or saved.get("token", ""),
                  timeout_s=int(seconds))


def save_config(patch: Json, env: Mapping[str, str] | None = None) -> Path:
    """Save settings for later runs, keeping what was saved before. The
    file is readable only by its owner, since it may hold a token.

    Args:
        patch (Json): The settings to change (url, token).
        env (Mapping[str, str] | None): The environment; the process's own
            when None.

    Returns:
        Path: The file written.
    """
    home = home_dir(env)
    file = home / "config.json"
    home.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({**read_saved(home), **patch}, indent=2)
                    + "\n")
    file.chmod(0o600)
    return file
