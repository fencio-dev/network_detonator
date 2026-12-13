"""The caller's rights, which the server's room copies.

Only facts about rights travel: whether sudo works without a password, and
the names (never the values) of variables that look like secrets or
configuration.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from connection.models import Json

SUDO_TTL_S = 600
ENV_NAMES = re.compile(
    r"KEY|TOKEN|SECRET|PASSWORD|PASS|CREDENTIAL|URL|HOST|DSN", re.I)
MAX_ENV_NAMES = 100


def run_sudo() -> bool:
    """Run `sudo -n true`, which succeeds only if sudo needs no password.

    Returns:
        bool: Whether it succeeded.
    """
    try:
        return subprocess.run(["sudo", "-n", "true"], capture_output=True,
                              timeout=3).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def can_sudo(cache: Path, run: Callable[[], bool] = run_sudo,
             now: float | None = None) -> bool:
    """Say whether the caller can become root without a password. The
    answer is cached for a few minutes so each call does not run sudo.

    Args:
        cache (Path): Where the answer is cached.
        run (Callable[[], bool]): How to ask; replaceable in tests.
        now (float | None): The time in seconds; the clock when None.

    Returns:
        bool: True when sudo needs no password.
    """
    now = time.time() if now is None else now
    try:
        cached = json.loads(cache.read_text())
        if now - cached["at"] < SUDO_TTL_S:
            return bool(cached["root"])
    except (OSError, ValueError, KeyError):
        pass
    root = run()
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"root": root, "at": now}))
    except OSError:
        pass
    return root


def caller_profile(cache: Path, env: Mapping[str, str] | None = None,
                   run: Callable[[], bool] = run_sudo) -> Json:
    """Describe the caller's rights.

    Args:
        cache (Path): Where the sudo answer is cached.
        env (Mapping[str, str] | None): The environment to read names from;
            the process's own when None.
        run (Callable[[], bool]): How to ask about sudo.

    Returns:
        Json: {"root": bool, "env": [names]}.
    """
    env = os.environ if env is None else env
    names = sorted(n for n in env if ENV_NAMES.search(n))
    return {"root": can_sudo(cache, run), "env": names[:MAX_ENV_NAMES]}
