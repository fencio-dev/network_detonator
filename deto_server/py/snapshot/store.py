"""Keep each project's practice copy current, and hand out views of it.

The first time a project is seen it is copied into Docker as a base layer.
After that, each call only lists the files, hashes the ones whose size or
times moved, compares the Merkle roots, and writes what differs as one new
layer. Preparing runs in the background: a call that would have to wait
longer than its grace period is told the copy is not ready, and the next
call finds it done. Whatever need not finish before a call is answered,
removing views and merging layers, is left to a housekeeping thread.
"""

import hashlib
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as Waited
from contextlib import contextmanager
from pathlib import Path

from pydantic import BaseModel, Field

from core.settings import Settings
from snapshot import layers, manifest, rules, tree
from snapshot.manifest import FileState, Limits, Manifest

MAX_LAYERS = 10
HARD_MAX_LAYERS = 30  # past this a call waits: mounts have a size limit
ADD_MAX_FILES = 2000
ADD_MAX_BYTES = 200_000_000
PINNED_MAX_BYTES = 500_000_000
RETRY_AFTER_S = 600.0


class NotReady(Exception):
    """There is no practice copy to use for this call, and why."""


class Snapshot(BaseModel):
    """A practice copy at one moment.

    Fields:
        root_dir: The project folder it copies.
        root_hash: The Merkle root of what is in it.
        layers: Its layers, the oldest first.
        files: The relative paths it holds.
        written: How many files this update wrote.
        deleted: How many paths this update removed.
        canaries: The tokens of its decoy files.
    """

    root_dir: Path
    root_hash: str
    layers: list[str]
    files: set[str] = Field(default_factory=set)
    written: int = 0
    deleted: int = 0
    canaries: list[str] = Field(default_factory=list)


class Project:
    """One project folder's state inside this server."""

    def __init__(self, root: Path, folder: Path,
                 volume: layers.Volume) -> None:
        """Set where the project and its records are.

        Args:
            root (Path): The project folder.
            folder (Path): Where its manifest is kept.
            volume (layers.Volume): Where its layers are.
        """
        self.root = root
        self.file = folder / "manifest.json"
        self.volume = volume
        self.lock = threading.Lock()
        self.pending: Future[Snapshot] | None = None
        self.merging = False
        self.swept = False
        self.tree: tree.Folder | None = None  # of the copy, once built
        self.failed: tuple[float, str] | None = None

    def load(self) -> Manifest:
        """Read the manifest of the copy made earlier.

        Returns:
            Manifest: The manifest, or an empty one.
        """
        try:
            return Manifest.model_validate_json(self.file.read_text())
        except (OSError, ValueError):
            return Manifest(root_dir=str(self.root))


def contents(project: Project, paths: list[str],
             found: dict[str, FileState]) -> Iterator[layers.Item]:
    """Read files for a layer, recording each one's hash on the way.

    Args:
        project (Project): The project.
        paths (list[str]): Relative paths to read.
        found (dict[str, FileState]): States to fill in; a file that has
            vanished is dropped from it.

    Yields:
        layers.Item: One file of the layer.
    """
    for path in paths:
        state = found[path]
        try:
            content = manifest.read(project.root, path)
        except OSError:
            del found[path]
            continue
        state.hash = manifest.hash_of(path, content, state.executable)
        yield layers.Item(path=path, content=content,
                          executable=state.executable)


def merkle(files: dict[str, FileState]) -> tree.Folder:
    """Build the tree of a set of file states.

    Args:
        files (dict[str, FileState]): Path to state.

    Returns:
        tree.Folder: The sealed root.
    """
    return tree.build({path: state.hash for path, state in files.items()})


class Snapshots:
    """All the practice copies one server keeps."""

    def __init__(self, settings: Settings) -> None:
        """Set where copies and records are kept.

        Args:
            settings (Settings): Data folder, room image, limits.
        """
        self._settings = settings
        self._folder = settings.data_dir / "projects"
        self.owner = hashlib.sha256(
            str(settings.data_dir).encode()).hexdigest()[:8]
        self._projects: dict[Path, Project] = {}
        self._guard = threading.Lock()
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="snapshot")
        self._chores = ThreadPoolExecutor(1, thread_name_prefix="chores")

    def _later(self, job: Callable[[], None]) -> None:
        """Leave a job to the housekeeping thread.

        Args:
            job (Callable[[], None]): The job.

        Returns:
            None.
        """
        try:
            self._chores.submit(job)
        except RuntimeError:
            job()  # shutting down

    def settle(self) -> None:
        """Wait for the housekeeping queued so far.

        Returns:
            None.
        """
        self._chores.submit(lambda: None).result()

    def close(self) -> None:
        """Finish the housekeeping and remove the helper containers.

        Returns:
            None.
        """
        self._chores.shutdown(wait=True)
        for project in list(self._projects.values()):
            try:
                project.volume.close()
            except layers.LayerError:
                pass  # removed at the next start

    def refused(self, root: Path) -> str:
        """Say why a folder must never be copied, if it must not.

        Args:
            root (Path): The folder.

        Returns:
            str: The reason, or an empty string.
        """
        home = Path.home().resolve()
        if root == home or root in home.parents or root.parent == root:
            return f"{root} is too broad to copy"
        return ""

    def project(self, root: Path) -> Project:
        """Get the record of one project folder.

        Args:
            root (Path): The folder, resolved.

        Returns:
            Project: Its record.
        """
        with self._guard:
            if root not in self._projects:
                key = hashlib.sha256(str(root).encode()).hexdigest()[:12]
                self._projects[root] = Project(
                    root, self._folder / key, layers.Volume(
                        f"detonator-{self.owner}-{key}", self.owner,
                        self._settings.room_image, self._later))
            return self._projects[root]

    def current(self, root: Path, wait_s: float) -> Snapshot:
        """Get a copy that matches the project as it is now.

        Args:
            root (Path): The project folder.
            wait_s (float): The longest to wait for it.

        Returns:
            Snapshot: The up to date copy.

        Raises:
            NotReady: When it is not ready in time or cannot be made. The
                work carries on in the background.
        """
        root = root.resolve()
        reason = self.refused(root)
        if reason:
            raise NotReady(reason)
        project = self.project(root)
        if project.failed and time.time() - project.failed[0] < RETRY_AFTER_S:
            raise NotReady(project.failed[1])
        deadline = time.monotonic() + wait_s
        try:
            earlier = project.pending
            if earlier is not None and not earlier.done():
                earlier.result(timeout=wait_s)
            project.pending = self._pool.submit(self._update, project)
            return project.pending.result(
                timeout=max(0.0, deadline - time.monotonic()))
        except Waited:
            raise NotReady("the practice copy is still being prepared") \
                from None
        except manifest.TooLarge as error:
            project.failed = (time.time(), f"the folder is too big: {error}")
            raise NotReady(project.failed[1]) from None
        except (layers.LayerError, OSError) as error:
            self._forget(project)
            raise NotReady(f"the practice copy failed: {error}") from None

    @staticmethod
    def _forget(project: Project) -> None:
        """Drop what is known of a copy, so that it is made again.

        Args:
            project (Project): The project.

        Returns:
            None.
        """
        project.file.unlink(missing_ok=True)
        project.swept, project.tree = False, None

    def prepare(self, root: Path) -> None:
        """Start bringing a project's copy up to date, without waiting.

        Args:
            root (Path): The project folder.

        Returns:
            None.
        """
        try:
            self.current(root, 0)
        except NotReady:
            pass

    def _update(self, project: Project) -> Snapshot:
        """Bring the copy in Docker up to date with the folder.

        Args:
            project (Project): The project.

        Returns:
            Snapshot: The copy as it now is.

        Raises:
            manifest.TooLarge: The folder is over the limits.
            layers.LayerError: Docker could not store it.
        """
        with project.lock:
            old = project.load()
            if not project.swept:
                project.volume.sweep(old.layers + old.garbage)
                project.swept = True
            found = manifest.scan(
                project.root, old.pinned, Limits(
                    files=self._settings.max_project_files,
                    bytes=self._settings.max_project_mb * 1_000_000))
            new = old.model_copy(update={"used_at": time.time()})
            written: list[str] = []
            deleted: list[str] = []
            if not old.layers:
                need = 2 * sum(s.size for s in found.values())
                if project.volume.free_bytes() < need:
                    raise layers.LayerError("Docker's disk is too full")
                written = sorted(found)
                new.layers = [project.volume.write(
                    contents(project, written, found))]
                project.tree = merkle(found)
                new.root_hash = project.tree.digest
            else:
                written, deleted = self._changes(project, old, found)
                if written or deleted:
                    gone = [layers.Item(path=p) for p in deleted]
                    new.layers = old.layers + [project.volume.write(
                        [*gone, *contents(project, written, found)])]
                if project.tree is not None:
                    new.root_hash = project.tree.digest
            new.files = found
            new.pinned = [p for p in old.pinned if p in found]
            if len(new.layers) > HARD_MAX_LAYERS:
                project.volume.drop(new.garbage)
                new.garbage = new.layers
                new.layers = [project.volume.merge(new.layers)]
            new.save(project.file)
            if len(new.layers) > MAX_LAYERS and not project.merging:
                project.merging = True
                self._later(lambda: self._merge(project))
            return Snapshot(
                root_dir=project.root, root_hash=new.root_hash,
                layers=new.layers, files=set(found), written=len(written),
                deleted=len(deleted), canaries=sorted({
                    rules.canary_token(p.rsplit("/", 1)[-1]) for p in found
                    if rules.is_secret(p.rsplit("/", 1)[-1])}))

    def _merge(self, project: Project) -> None:
        """Join a project's layers into one, while calls carry on.

        The layers are never changed, so they are joined without holding
        the lock; layers added meanwhile stay on top of the result.

        Args:
            project (Project): The project.

        Returns:
            None.
        """
        try:
            with project.lock:
                stack = project.load().layers
            merged = project.volume.merge(stack)
            with project.lock:
                record = project.load()
                if record.layers[:len(stack)] != stack:
                    project.volume.drop([merged])
                    return
                project.volume.drop(record.garbage)
                record.garbage = stack
                record.layers = [merged, *record.layers[len(stack):]]
                record.save(project.file)
        except (layers.LayerError, OSError):
            pass  # the next call tries again
        finally:
            project.merging = False

    def _changes(self, project: Project, old: Manifest,
                 found: dict[str, FileState]
                 ) -> tuple[list[str], list[str]]:
        """Hash what may have changed and compare the two trees.

        When no file's size or times moved, no tree is built at all.

        Args:
            project (Project): The project; its tree is brought up to date.
            old (Manifest): The copy as it is.
            found (dict[str, FileState]): The folder as it is; hashes are
                filled in.

        Returns:
            tuple[list[str], list[str]]: Paths to write and to delete.
        """
        moved = False
        for path, state in list(found.items()):
            before = old.files.get(path)
            if before is not None and before.same_as(state):
                state.hash = before.hash
                continue
            moved = True
            try:
                state.hash = manifest.hash_of(
                    path, manifest.read(project.root, path), state.executable)
            except OSError:
                del found[path]
        if not moved and found.keys() == old.files.keys():
            return [], []
        known = project.tree
        if known is None or known.digest != old.root_hash:
            known = merkle(old.files)
        project.tree = merkle(found)
        change = tree.diff(known, project.tree)
        return change.written, change.deleted

    def add(self, root: Path, wanted: list[str], wait_s: float
            ) -> tuple[Snapshot, list[str]]:
        """Add left-out files a command needs, within limits.

        Args:
            root (Path): The project folder.
            wanted (list[str]): Relative paths of files or folders.
            wait_s (float): The longest to wait.

        Returns:
            tuple[Snapshot, list[str]]: The updated copy and what was added.

        Raises:
            NotReady: When the copy cannot be brought up to date.
        """
        root = root.resolve()
        project = self.project(root)
        with project.lock:
            record = project.load()
            added: list[str] = []
            size = 0
            kept = sum(record.files[p].size for p in record.pinned
                       if p in record.files)
            for path, named in self._files_under(root, wanted):
                state = manifest.state_of(str(root / path))
                if state is None or path in record.files:
                    continue
                if not named and state.size > rules.MAX_FILE_BYTES:
                    continue  # a folder does not drag its large files in
                if (size + state.size > ADD_MAX_BYTES
                        or kept + size + state.size > PINNED_MAX_BYTES
                        or len(added) >= ADD_MAX_FILES):
                    break
                size += state.size
                added.append(path)
            if added:
                record.pinned = sorted({*record.pinned, *added})
                record.save(project.file)
        return self.current(root, wait_s), added

    @staticmethod
    def _files_under(root: Path,
                     wanted: list[str]) -> Iterator[tuple[str, bool]]:
        """List the files that wanted paths stand for.

        Args:
            root (Path): The project folder.
            wanted (list[str]): Relative paths of files or folders.

        Yields:
            tuple[str, bool]: A relative file path inside the project, and
                whether it was named itself rather than found in a folder.
        """
        for item in wanted:
            path = (root / item).resolve()
            if root not in path.parents:
                continue
            folder = path.is_dir()
            for file in path.rglob("*") if folder else [path]:
                if file.is_file() and not file.is_symlink():
                    yield file.relative_to(root).as_posix(), not folder

    @contextmanager
    def view(self, snapshot: Snapshot) -> Iterator[str]:
        """Give a throwaway, writable view of a copy.

        Args:
            snapshot (Snapshot): The copy.

        Yields:
            str: The name of the volume to mount in the room.

        Raises:
            layers.LayerError: Docker could not set up the view.
        """
        project = self.project(snapshot.root_dir)
        try:
            with project.volume.view(snapshot.layers) as name:
                yield name
        except layers.LayerError:
            self._forget(project)
            raise

    def start_up(self) -> None:
        """Clear what a stopped server left behind and drop unused copies.

        Views and temporary copies of this server are removed, and project
        copies not used for the retention period are deleted.

        Returns:
            None.
        """
        for folder in Path(tempfile.gettempdir()).glob("detonator-ws-*"):
            shutil.rmtree(folder, ignore_errors=True)
        try:
            mine = {p.volume.helper for p in list(self._projects.values())}
            for name in layers.containers(self.owner):
                if name not in mine:
                    layers.remove_container(name)
            for name in layers.leftovers(self.owner, "view"):
                layers.remove(name)
            days = self._settings.retention_days
            for file in self._folder.glob("*/manifest.json"):
                record = Manifest.model_validate_json(file.read_text())
                if days and time.time() - record.used_at > days * 86400:
                    layers.remove(
                        f"detonator-{self.owner}-{file.parent.name}")
                    shutil.rmtree(file.parent, ignore_errors=True)
        except (layers.LayerError, OSError, ValueError):
            pass  # Docker may be down; rehearsals will say so

    def remove_all(self) -> int:
        """Delete every copy this server made.

        Returns:
            int: How many project volumes were removed.
        """
        self.settle()
        for name in layers.containers(self.owner):
            layers.remove_container(name)
        for name in layers.leftovers(self.owner, "view"):
            layers.remove(name)
        volumes = layers.leftovers(self.owner, "project")
        for name in volumes:
            layers.remove(name)
        shutil.rmtree(self._folder, ignore_errors=True)
        return len(volumes)
