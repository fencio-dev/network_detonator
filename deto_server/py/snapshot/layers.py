"""The practice copy inside Docker: layers that are never changed once
written, and a throwaway view of them for each rehearsal.

One Docker volume per project holds:

    layers/<id>/        files of one layer; a deletion is a 0/0 character
                        device, which the overlay file system reads as
                        "this path is gone"
    views/<id>/{u,w}    the throwaway top of one view

A view is a volume of type overlay that Docker mounts itself, so the room
needs no extra permission: it sees the layers stacked (newest on top) and
writes only into the view's own empty top.

Work on the volume is done by one helper container per project that stays
running: entering it takes a fraction of the time of starting a new one.
"""

import subprocess
import tarfile
import threading
import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from io import BytesIO

from pydantic import BaseModel

from room.environment import clean_env
from snapshot import rules

HELPER_CAPS = ["CHOWN", "DAC_OVERRIDE", "FOWNER", "MKNOD"]
LABEL_OWNER = "detonator.owner"
LABEL_KIND = "detonator.kind"
BATCH_BYTES = 64_000_000


class LayerError(RuntimeError):
    """Docker could not store or show the practice copy."""


class Item(BaseModel):
    """One entry of a layer.

    Fields:
        path: Relative path in the project.
        content: The file's bytes; None marks the path as deleted.
        executable: Whether the file may be run.
    """

    path: str
    content: bytes | None = None
    executable: bool = False


def docker(*args: str, timeout: float = 120,
           data: bytes | None = None) -> str:
    """Run one docker command.

    Args:
        *args (str): The arguments after "docker".
        timeout (float): Seconds to wait.
        data (bytes | None): Sent to the command's standard input.

    Returns:
        str: What it printed.

    Raises:
        LayerError: When it fails or takes too long.
    """
    try:
        done = subprocess.run(["docker", *args], input=data,
                              capture_output=True, env=clean_env(),
                              timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise LayerError(f"docker {args[0]}: {error}") from error
    if done.returncode != 0:
        raise LayerError(f"docker {args[0]}: "
                         + done.stderr.decode(errors="replace")[-300:])
    return done.stdout.decode(errors="replace").strip()


def entry(name: str, kind: bytes, mode: int) -> tarfile.TarInfo:
    """Make a tar entry owned by the room's user.

    Args:
        name (str): The path inside the layer.
        kind (bytes): The tar entry type.
        mode (int): The permission bits.

    Returns:
        tarfile.TarInfo: The entry.
    """
    info = tarfile.TarInfo(name)
    info.type, info.mode = kind, mode
    info.uid = info.gid = rules.ROOM_UID
    return info


def archive(items: Iterable[Item]) -> bytes:
    """Pack a layer's entries, with their folders, as a tar archive.

    Args:
        items (Iterable[Item]): Files and deletions.

    Returns:
        bytes: The archive.
    """
    out = BytesIO()
    folders: set[str] = set()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for item in items:
            parts = item.path.split("/")
            for i in range(1, len(parts)):
                folder = "/".join(parts[:i])
                if folder not in folders:
                    folders.add(folder)
                    tar.addfile(entry(folder, tarfile.DIRTYPE, 0o755))
            if item.content is None:
                info = entry(item.path, tarfile.CHRTYPE, 0o644)
                info.uid = info.gid = 0
                info.devmajor = info.devminor = 0
                tar.addfile(info)
                continue
            mode = 0o755 if item.executable else 0o644
            info = entry(item.path, tarfile.REGTYPE, mode)
            info.size = len(item.content)
            tar.addfile(info, BytesIO(item.content))
    return out.getvalue()


def now(job: Callable[[], None]) -> None:
    """Run a housekeeping job at once.

    Args:
        job (Callable[[], None]): The job.

    Returns:
        None.
    """
    job()


class Volume:
    """One project's layers and views.

    Attributes:
        name: The Docker volume's name.
    """

    def __init__(self, name: str, owner: str, image: str,
                 later: Callable[[Callable[[], None]], None] = now) -> None:
        """Say which volume to use.

        Args:
            name (str): The volume's name.
            owner (str): Which detonator it belongs to, for cleanup.
            image (str): The room image, used for the helper container.
            later (Callable[[Callable[[], None]], None]): Takes a job that
                need not finish before the caller is answered.
        """
        self.name = name
        self.helper = f"{name}-helper"
        self._owner = owner
        self._image = image
        self._later = later
        self._mount = ""
        self._running = False
        self._starting = threading.Lock()

    def mountpoint(self) -> str:
        """Create the volume if needed and say where Docker keeps it.

        Returns:
            str: The path inside Docker's machine.
        """
        if not self._mount:
            docker("volume", "create", "--label",
                   f"{LABEL_OWNER}={self._owner}", "--label",
                   f"{LABEL_KIND}=project", self.name)
            self._mount = docker("volume", "inspect", "-f",
                                 "{{.Mountpoint}}", self.name)
        return self._mount

    def _guarded(self) -> list[str]:
        """Give the limits every helper runs under.

        Returns:
            list[str]: docker run arguments: no network, few capabilities.
        """
        return ["--network", "none", "--cap-drop", "ALL",
                *[x for c in HELPER_CAPS for x in ("--cap-add", c)],
                "-v", f"{self.name}:/v"]

    def _start_helper(self) -> None:
        """Start the helper container if it is not running.

        Returns:
            None.
        """
        with self._starting:
            if self._running:
                return
            self.mountpoint()
            docker("rm", "-f", self.helper)  # one left by an earlier run
            docker("run", "-d", "--name", self.helper, "--label",
                   f"{LABEL_OWNER}={self._owner}", "--label",
                   f"{LABEL_KIND}=helper", *self._guarded(),
                   "--entrypoint", "sleep", self._image, "infinity")
            self._running = True

    def _alive(self) -> bool:
        """Say whether the helper container is still running.

        Returns:
            bool: False when it is gone or stopped.
        """
        try:
            return docker("inspect", "-f", "{{.State.Running}}",
                          self.helper) == "true"
        except LayerError:
            return False

    def shell(self, script: str, data: bytes | None = None) -> str:
        """Run a script on the volume in the helper container.

        The helper is trusted code of ours and never runs anything of the
        agent's. It is started again if Docker lost it.

        Args:
            script (str): A shell script; the volume is at /v.
            data (bytes | None): Sent to the script's standard input.

        Returns:
            str: What the script printed.
        """
        args = ["exec", *(["-i"] if data is not None else []),
                self.helper, "sh", "-c", script]
        self._start_helper()
        try:
            return docker(*args, data=data)
        except LayerError:
            if self._alive():
                raise
        self._running = False
        self._start_helper()
        return docker(*args, data=data)

    def close(self) -> None:
        """Remove the helper container.

        Returns:
            None.
        """
        docker("rm", "-f", self.helper)
        self._running = False

    def sweep(self, keep: list[str]) -> None:
        """Delete what a stopped server left in the volume.

        Args:
            keep (list[str]): Ids of the layers still in use.

        Returns:
            None.
        """
        kept = " ".join(keep)
        self.shell(
            "rm -rf /v/views; for d in /v/layers/*; do "
            f"case ' {kept} ' in *\" ${{d##*/}} \"*) ;; "
            '*) rm -rf "$d";; esac; done')

    def free_bytes(self) -> int:
        """Say how much room is left on Docker's disk.

        Returns:
            int: Free bytes.
        """
        return int(self.shell("df -B1 --output=avail /v | tail -1"))

    def write(self, items: Iterable[Item]) -> str:
        """Write a new layer, in batches so memory stays small.

        Args:
            items (Iterable[Item]): Files and deletions, read as needed.

        Returns:
            str: The new layer's id.
        """
        layer = uuid.uuid4().hex[:12]
        target = f"/v/layers/{layer}"
        unpack = f"mkdir -p {target} && tar -C {target} -xf -"
        batch: list[Item] = []
        size = 0
        for item in items:
            batch.append(item)
            size += len(item.content or b"")
            if size >= BATCH_BYTES:
                self.shell(unpack, archive(batch))
                batch, size = [], 0
        self.shell(unpack, archive(batch))
        return layer

    def options(self, layers: list[str], view: str) -> str:
        """Write the overlay mount options of a view.

        Args:
            layers (list[str]): Layer ids, the oldest first.
            view (str): The view's id.

        Returns:
            str: The options, with the newest layer on top.
        """
        base = self.mountpoint()
        lower = ":".join(f"{base}/layers/{x}" for x in reversed(layers))
        return (f"lowerdir={lower},upperdir={base}/views/{view}/u,"
                f"workdir={base}/views/{view}/w")

    @contextmanager
    def view(self, layers: list[str]) -> Iterator[str]:
        """Give a throwaway, writable view of the layers.

        Args:
            layers (list[str]): Layer ids, the oldest first.

        Yields:
            str: The name of a volume to mount; it is removed later.
        """
        view = uuid.uuid4().hex[:12]
        name = f"{self.name}-view-{view}"
        self.shell(f"mkdir -p /v/views/{view}/u /v/views/{view}/w && "
                   f"chown {rules.ROOM_UID}:{rules.ROOM_UID} "
                   f"/v/views/{view}/u")
        docker("volume", "create", "--driver", "local",
               "--label", f"{LABEL_OWNER}={self._owner}",
               "--label", f"{LABEL_KIND}=view",
               "--opt", "type=overlay", "--opt", "device=overlay",
               "--opt", "o=" + self.options(layers, view), name)
        try:
            yield name
        finally:
            self._later(lambda: self._discard(name, view))

    def _discard(self, name: str, view: str) -> None:
        """Remove a view that has been used.

        Args:
            name (str): The view's volume.
            view (str): The view's id.

        Returns:
            None.
        """
        try:
            docker("volume", "rm", "-f", name)
            self.shell(f"rm -rf /v/views/{view}")
        except LayerError:
            pass  # swept up at the next start

    def merge(self, layers: list[str]) -> str:
        """Join a stack of layers into one new base layer.

        The old layers are left in place: a running room may still be
        looking at them.

        Args:
            layers (list[str]): Layer ids, the oldest first.

        Returns:
            str: The new layer's id.
        """
        merged = uuid.uuid4().hex[:12]
        self.mountpoint()
        with self.view(layers) as name:
            # its own container: the view cannot be added to the helper
            docker("run", "--rm", *self._guarded(), "-v", f"{name}:/view:ro",
                   "--entrypoint", "sh", self._image, "-c",
                   f"mkdir -p /v/layers/{merged} && "
                   f"cp -a /view/. /v/layers/{merged}/", timeout=600)
        return merged

    def drop(self, layers: list[str]) -> None:
        """Delete layers no view uses any more.

        Args:
            layers (list[str]): Layer ids.

        Returns:
            None.
        """
        if layers:
            self.shell("rm -rf " + " ".join(f"/v/layers/{x}" for x in layers))


def leftovers(owner: str, kind: str) -> list[str]:
    """List this detonator's volumes of one kind.

    Args:
        owner (str): Which detonator.
        kind (str): project or view.

    Returns:
        list[str]: Volume names.
    """
    out = docker("volume", "ls", "-q",
                 "--filter", f"label={LABEL_OWNER}={owner}",
                 "--filter", f"label={LABEL_KIND}={kind}")
    return out.split()


def remove(volume: str) -> None:
    """Delete a volume.

    Args:
        volume (str): Its name.

    Returns:
        None.
    """
    docker("volume", "rm", "-f", volume)


def containers(owner: str) -> list[str]:
    """List this detonator's helper containers.

    Args:
        owner (str): Which detonator.

    Returns:
        list[str]: Container names.
    """
    out = docker("ps", "-a", "--format", "{{.Names}}",
                 "--filter", f"label={LABEL_OWNER}={owner}",
                 "--filter", f"label={LABEL_KIND}=helper")
    return out.split()


def remove_container(name: str) -> None:
    """Delete a container, running or not.

    Args:
        name (str): Its name.

    Returns:
        None.
    """
    docker("rm", "-f", name)
