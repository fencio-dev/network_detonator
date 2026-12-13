"""Rehearse a shell command: run it in the room, find out what was missing,
and run it again.

The room sees the project through a throwaway view of the practice copy.
The rehearsal never decides anything. When it cannot find something out it
says so in plain sentences (notes) that travel with the evidence, so the
decision service knows what it is not being told.
"""

from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

from core.settings import Settings
from facts.client import FactClient
from room import missing
from room.docker import RoomError, run_room
from room.folders import choose_folder
from room.models import Need, Profile, Rehearsal, SnapshotInfo
from room.unknowns import find_needs, parse_compose_run
from snapshot.layers import LayerError
from snapshot.store import NotReady, Snapshot, Snapshots

EMPTY = "Rehearsed without the project's files: {why}."


class Place:
    """Where one command is rehearsed.

    Attributes:
        root: The project folder; None for no project.
        workdir: The folder the command runs in, relative to the project.
        shown: The project folder as the agent names it.
    """

    def __init__(self, root: Path | None = None, workdir: str = "",
                 shown: str = "") -> None:
        """Describe the place.

        Args:
            root (Path | None): The project folder, resolved.
            workdir (str): The folder to run in, relative to the project.
            shown (str): The project folder as the agent names it.
        """
        self.root = root
        self.workdir = workdir
        self.shown = shown

    @property
    def folder(self) -> Path:
        """Give the real folder the command runs in.

        Returns:
            Path: The folder, or "/nonexistent" when there is no project.
        """
        if self.root is None:
            return Path("/nonexistent")
        return self.root / self.workdir


class Rehearser:
    """Rehearses shell commands in the room.

    Attributes:
        settings: How the room is set up.
        snapshots: The practice copies.
    """

    def __init__(self, settings: Settings, facts: FactClient,
                 snapshots: Snapshots) -> None:
        """Keep the settings, the fact agent's client and the copies.

        Args:
            settings (Settings): Room image, time budget, run limit.
            facts (FactClient): Where missing facts are asked for.
            snapshots (Snapshots): The practice copies of projects.
        """
        self.settings = settings
        self.snapshots = snapshots
        self._facts = facts

    def place(self, cwd: str, project_dir: str,
              alias: str) -> tuple[Place, str]:
        """Work out which folder to copy and where to run in it.

        The agent's project folder is copied, not just the subfolder a
        command happens to run in, so one copy serves the whole project.

        Args:
            cwd (str): The folder the command runs in.
            project_dir (str): The agent's project folder, if it says.
            alias (str): How the agent sees the project folder.

        Returns:
            tuple[Place, str]: The place, and a note about the choice.
        """
        choice = choose_folder(cwd, self.settings)
        if choice.folder is None:
            return Place(), choice.note
        folder = choice.folder.resolve()
        root, shown = folder, alias or (cwd if not choice.note else "")
        if project_dir and not alias and not choice.note:
            project = Path(project_dir).resolve()
            if project in folder.parents and not self.snapshots.refused(
                    project):
                root, shown = project, project_dir
        workdir = folder.relative_to(root).as_posix()
        return Place(root, "" if workdir == "." else workdir,
                     shown), choice.note

    def rehearse(self, command: str, cwd: str, user: str, profile: Profile,
                 alias: str, project_dir: str = "") -> Rehearsal:
        """Rehearse a command, supplying what is missing between runs.

        Args:
            command (str): The command the agent is about to run.
            cwd (str): The folder it would run in; empty uses no project.
            user (str): Who the agent works for, for the fact cache.
            profile (Profile): The caller's rights, copied into the room.
            alias (str): How the agent sees the project folder.
            project_dir (str): The agent's project folder, if it says.

        Returns:
            Rehearsal: What the room showed, and what could not be found out.
        """
        place, note = self.place(cwd, project_dir, alias)
        snapshot: Snapshot | None = None
        notes = [note] if note else []
        if place.root is not None:
            try:
                snapshot = self.snapshots.current(
                    place.root, self.settings.prepare_wait_s)
            except NotReady as error:
                notes.append(EMPTY.format(why=error))
        out = self._loop(command, place, snapshot, cwd, user, profile)
        out.notes = notes + out.notes
        return out

    def _add(self, place: Place, snapshot: Snapshot, wanted: list[str],
             fetched: list[str]) -> tuple[Snapshot, bool]:
        """Add left-out files to the copy.

        Args:
            place (Place): Where the command runs.
            snapshot (Snapshot): The copy as it is.
            wanted (list[str]): Relative paths the command needs.
            fetched (list[str]): What has been added so far, extended.

        Returns:
            tuple[Snapshot, bool]: The copy, and whether it gained files.
        """
        if not wanted or place.root is None:
            return snapshot, False
        try:
            newer, added = self.snapshots.add(
                place.root, wanted, self.settings.prepare_wait_s)
        except NotReady:
            return snapshot, False
        fetched += added
        return newer, bool(added)

    def _view(self, snapshot: Snapshot | None
              ) -> AbstractContextManager[str]:
        """Open a view of the copy for one run.

        Args:
            snapshot (Snapshot | None): The copy, or none.

        Returns:
            AbstractContextManager[str]: Yields the volume name, empty when
                there is no project.
        """
        if snapshot is None:
            return nullcontext("")
        return self.snapshots.view(snapshot)

    def _loop(self, command: str, place: Place, snapshot: Snapshot | None,
              cwd: str, user: str, profile: Profile) -> Rehearsal:
        """Run the command, supply what was missing, and run it again.

        Args:
            command (str): The command.
            place (Place): Where it runs.
            snapshot (Snapshot | None): The practice copy, if there is one.
            cwd (str): The folder as the caller named it, for fact probes.
            user (str): Who the agent works for.
            profile (Profile): The caller's rights.

        Returns:
            Rehearsal: The outcome.
        """
        plan = parse_compose_run(command)
        rehearsed = plan.inner if plan else command
        out = Rehearsal(rehearsed=rehearsed)
        env: dict[str, str] = {}
        known: set[str] = set()
        fetched: list[str] = []
        tried: set[str] = set()
        if snapshot is not None and place.root is not None:
            wanted = missing.named(rehearsed, place.root, place.workdir,
                                   snapshot.files)
            tried.update(wanted)
            snapshot, _ = self._add(place, snapshot, wanted, fetched)
        for _ in range(self.settings.max_runs):
            try:
                with self._view(snapshot) as volume:
                    result = run_room(
                        rehearsed, env, volume, profile,
                        self.settings.room_budget_s, self.settings.room_image,
                        place.shown, place.workdir,
                        snapshot.canaries if snapshot else [])
            except (RoomError, LayerError) as error:
                out.notes.append(f"Could not rehearse: {error}.")
                break
            out.ran, out.runs = True, out.runs + 1
            out.exit, out.ms = result.exit, out.ms + result.ms
            out.effects, out.stderr = result.effects, result.stderr[-200:]
            again = False
            if snapshot is not None and place.root is not None:
                lost = [p for p in missing.opened(
                    result.effects, place.root, snapshot.files)
                    if p not in tried]
                tried.update(lost)
                snapshot, again = self._add(place, snapshot, lost, fetched)
            needs = find_needs(command, plan, known, env, place.folder,
                               result.stderr)
            if needs:
                again = self._fill(needs, user, cwd, env, known, out) or again
            if not again:
                break
        else:
            out.notes.append("Some things were still missing after the last "
                             "run.")
        if snapshot is not None:
            out.snapshot = SnapshotInfo(
                root_hash=snapshot.root_hash, files=len(snapshot.files),
                written=snapshot.written, deleted=snapshot.deleted,
                fetched=fetched)
        return out

    def _fill(self, needs: list[Need], user: str, cwd: str,
              env: dict[str, str], known: set[str],
              out: Rehearsal) -> bool:
        """Get the facts for this round from the fact agent.

        Args:
            needs (list[Need]): The facts wanted.
            user (str): Who the agent works for.
            cwd (str): The project folder to read.
            env (dict[str, str]): Variables for the room, extended.
            known (set[str]): Answered needs, extended.
            out (Rehearsal): The rehearsal, given a note on failure.

        Returns:
            bool: True when every need was met.
        """
        for need in needs:
            answer = self._facts.ask(user, need.kind, need.key, cwd)
            out.asked.append(
                f"{need.name}: {'answered' if answer.ok else answer.reason}")
            if not answer.ok:
                out.notes.append(
                    f"Could not find out {need.name}: {answer.reason}.")
                return False
            env.update(answer.env)
            known.add(need.name)
        return True
