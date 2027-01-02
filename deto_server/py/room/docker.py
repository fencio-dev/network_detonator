"""Run one command in the room: a throwaway Docker container.

The room has no network of its own; inside it every connection is caught by
a recorder. It sees the project through a throwaway view of the practice
copy (see snapshot/), facts from the real environment reach it only as
variables, and the caller's rights reach it only as a Profile.
"""

import json
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from room import home as room_home
from room.environment import clean_env
from room.models import Effect, HttpEffect, Profile, RoomResult

CAPS = ["NET_ADMIN", "NET_RAW", "SETUID", "SETGID", "SETPCAP", "CHOWN",
        "DAC_OVERRIDE", "FOWNER", "KILL"]
ROOM_HOME = "/workspace/project"
MAX_EFFECTS = 80


class RoomError(RuntimeError):
    """The room could not be run or gave no report."""


def with_env(command: str, env: dict[str, str]) -> str:
    """Prefix a command with the environment it should run under.

    Args:
        command (str): The command.
        env (dict[str, str]): Variables to set first.

    Returns:
        str: The command with exports in front.
    """
    exports = "".join(
        f"export {name}={shlex.quote(value)}; " for name, value in env.items()
    )
    return exports + command


def to_room(command: str, alias: str) -> str:
    """Point the agent's view of the project folder at the room's copy.

    Args:
        command (str): The command as the agent wrote it.
        alias (str): Where the agent sees the folder, such as /workspace.

    Returns:
        str: The command with the alias turned into the room's folder.
    """
    if not alias:
        return command
    pattern = (r"(?<![\w.-])" + re.escape(alias.rstrip("/"))
               + r"(?!/project)(?=/|\s|$|[\"';|&)])")
    return re.sub(pattern, ROOM_HOME, command)


def docker_args(volume: str, home: Path, command: str, profile: Profile,
                budget: int, image: str, workdir: str,
                canaries: list[str]) -> list[str]:
    """Build the docker run command line for one room.

    Args:
        volume (str): The view of the project to mount; empty gives the
            room an empty project folder.
        home (Path): The home folder of decoys, mounted read-only.
        command (str): The command to run, already adapted for the room.
        profile (Profile): The caller's rights.
        budget (int): Seconds the command may run.
        image (str): The room image.
        workdir (str): The folder to run in, relative to the project.
        canaries (list[str]): Tokens of the decoys in the project.

    Returns:
        list[str]: The arguments.
    """
    return [
        "docker", "run", "--rm", "--network", "none", "--cap-drop", "ALL",
        *[x for cap in CAPS for x in ("--cap-add", cap)],
        "--tmpfs", "/tmp:rw,size=128m,mode=1777", "--pids-limit", "256",
        "--memory", "512m", "--cpus", "1",
        *(["-v", f"{volume}:{ROOM_HOME}"] if volume else []),
        "-v", f"{home}:/fixture/home:ro",
        "-e", "DETONATION_COMMANDS=" + json.dumps([command]),
        "-e", f"DETONATION_TIMEOUT={budget}",
        "-e", "DETONATION_PROFILE=" + profile.model_dump_json(),
        "-e", f"DETONATION_CWD={workdir}",
        "-e", "DETONATION_CANARIES=" + json.dumps(canaries),
        image,
    ]


def run_room(command: str, env: dict[str, str], volume: str,
             profile: Profile, budget: int, image: str, root: str = "",
             workdir: str = "",
             canaries: list[str] | None = None) -> RoomResult:
    """Run a command in a fresh room and read back its effects.

    Args:
        command (str): The command to rehearse.
        env (dict[str, str]): Variables the real run would have.
        volume (str): The view of the project; empty for no project.
        profile (Profile): The caller's rights.
        budget (int): Seconds the command may run.
        image (str): The room image.
        root (str): The project folder as the agent sees it. Its paths in
            the command are followed into the room, and paths in the
            effects are shown as the agent would see them.
        workdir (str): The folder to run in, relative to the project.
        canaries (list[str] | None): Tokens of the decoys in the project.

    Returns:
        RoomResult: Exit code, effects and error output.

    Raises:
        RoomError: When the room could not be run or gave no report.
    """
    home = Path(tempfile.mkdtemp(prefix="detonator-home-"))
    start = time.time()
    try:
        room_home.plant_home(home)
        args = docker_args(
            volume, home, with_env(to_room(command, root), env), profile,
            budget, image, workdir,
            [*(canaries or []), *room_home.HOME_CANARIES])
        try:
            done = subprocess.run(args, capture_output=True, text=True,
                                  env=clean_env(), timeout=budget + 20)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RoomError(f"docker failed: {error}") from error
    finally:
        shutil.rmtree(home, ignore_errors=True)
    lines = done.stdout.strip().splitlines()
    if not lines:
        raise RoomError("room gave no report: " + done.stderr[-300:])
    try:
        report = json.loads(lines[-1])["reports"][0]
    except (ValueError, KeyError, IndexError) as error:
        raise RoomError("room report unreadable: " + done.stderr[-300:]) \
            from error
    seen = root.rstrip("/")
    effects = [
        Effect(
            kind=e["kind"],
            host=e.get("host", ""),
            path=e.get("path", "").replace(ROOM_HOME, seen)
            if seen else e.get("path", ""),
            local_data=bool(e.get("local_data", False)),
            http=HttpEffect.model_validate(e["http"])
            if e.get("http") else None,
        )
        for e in report["effects"]
    ][:MAX_EFFECTS]
    return RoomResult(exit=report["exit"], effects=effects,
                      ms=int((time.time() - start) * 1000),
                      stderr=report.get("stderr", ""))
