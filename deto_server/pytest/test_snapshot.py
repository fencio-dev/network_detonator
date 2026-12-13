"""The practice copy's logic, with the Docker layers replaced by memory."""

import os
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest

from core.settings import Settings
from room import missing
from room.models import Effect
from snapshot import layers, manifest, store, tree


class MemoryVolume:
    """Stands in for a Docker volume: keeps layers as dictionaries."""

    made: dict = {}
    slow = threading.Event()

    def __init__(self, name, owner, image, later=None):
        self.name = name
        self.helper = name + "-helper"
        self.layers = self.made.setdefault(name, {})
        self.writes = []

    def sweep(self, keep):
        for layer in [x for x in self.layers if x not in keep]:
            self.layers.pop(layer)

    def close(self):
        pass

    def free_bytes(self):
        return 10**12

    def write(self, items):
        if self.slow.is_set():
            self.slow.wait_for_release.wait(5)
        content = {i.path: i.content for i in items}
        layer = f"layer{len(self.layers)}"
        self.layers[layer] = content
        self.writes.append(content)
        return layer

    def merge(self, stack):
        merged = f"layer{len(self.layers)}"
        self.layers[merged] = seen(self, stack)
        return merged

    def drop(self, stack):
        for layer in stack:
            self.layers.pop(layer)

    @contextmanager
    def view(self, stack):
        yield "view"


def seen(volume, stack):
    """What a view of a stack of layers would show."""
    files = {}
    for layer in stack:
        for path, content in volume.layers[layer].items():
            if content is None:
                for old in [p for p in files
                            if p == path or p.startswith(path + "/")]:
                    del files[old]
            else:
                files[path] = content
    return files


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "shop"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("print(1)")
    (root / "README.md").write_text("hi")
    (root / ".env").write_text("API_KEY=real-secret")
    (root / "target").mkdir()
    (root / "target" / "out.bin").write_text("built")
    return root.resolve()


@pytest.fixture
def snapshots(tmp_path, monkeypatch):
    MemoryVolume.made = {}
    MemoryVolume.slow = threading.Event()
    monkeypatch.setattr(store.layers, "Volume", MemoryVolume)
    return store.Snapshots(Settings(data_dir=tmp_path / "data"))


def contents(snapshots, snapshot):
    volume = snapshots.project(snapshot.root_dir).volume
    return seen(volume, snapshot.layers)


def writes(snapshots, root):
    return snapshots.project(root).volume.writes


def test_the_first_copy_holds_the_project_without_build_output(
        snapshots, project):
    snap = snapshots.current(project, 10)
    got = contents(snapshots, snap)
    assert sorted(got) == [".env", "README.md", "src/app.py"]
    assert got["src/app.py"] == b"print(1)"
    assert len(snap.root_hash) == 64 and snap.written == 3


def test_a_secret_is_never_read_and_is_replaced_by_a_decoy(
        snapshots, project, monkeypatch):
    opened = []
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes",
                        lambda self: opened.append(self.name) or real(self))
    snap = snapshots.current(project, 10)
    assert ".env" not in opened
    assert contents(snapshots, snap)[".env"] == b"CANARY_ENV=decoy\n"
    assert snap.canaries == ["CANARY_ENV"]


def test_an_unchanged_project_writes_nothing_and_keeps_its_root_hash(
        snapshots, project):
    first = snapshots.current(project, 10)
    second = snapshots.current(project, 10)
    assert second.root_hash == first.root_hash
    assert second.layers == first.layers and second.written == 0
    assert len(writes(snapshots, project)) == 1


def test_only_what_changed_goes_into_the_new_layer(snapshots, project):
    first = snapshots.current(project, 10)
    (project / "src" / "app.py").write_text("print(2)")
    (project / "new.txt").write_text("n")
    (project / "README.md").unlink()
    second = snapshots.current(project, 10)
    assert second.root_hash != first.root_hash
    assert writes(snapshots, project)[-1] == {
        "README.md": None, "src/app.py": b"print(2)", "new.txt": b"n"}
    assert (second.written, second.deleted) == (2, 1)
    assert sorted(contents(snapshots, second)) == [
        ".env", "new.txt", "src/app.py"]


def test_touching_a_file_without_changing_it_writes_nothing(
        snapshots, project):
    first = snapshots.current(project, 10)
    os.utime(project / "README.md", (1, 1))
    assert snapshots.current(project, 10).layers == first.layers


def test_a_deleted_folder_is_removed_as_one_path(snapshots, project):
    snapshots.current(project, 10)
    (project / "src" / "app.py").unlink()
    (project / "src").rmdir()
    snapshots.current(project, 10)
    assert writes(snapshots, project)[-1] == {"src": None}


def change(snapshots, project, times):
    """Change a file and bring the copy up to date, several times over."""
    for i in range(times):
        (project / "count.txt").write_text(str(i))
        snap = snapshots.current(project, 10)
        snapshots.settle()
    return snap


def test_layers_are_merged_and_old_ones_dropped_one_merge_later(
        snapshots, project):
    change(snapshots, project, 25)
    snap = snapshots.current(project, 10)
    assert len(snap.layers) <= store.MAX_LAYERS
    assert contents(snapshots, snap)["count.txt"] == b"24"
    volume = snapshots.project(project).volume
    assert len(volume.layers) < 25


def test_a_call_is_answered_before_its_layers_are_merged(
        snapshots, project):
    gate = threading.Event()
    snapshots.current(project, 10)
    snapshots._later(lambda: gate.wait(5))  # housekeeping is busy
    for i in range(store.MAX_LAYERS):
        (project / "count.txt").write_text(str(i))
        snap = snapshots.current(project, 10)
    assert len(snap.layers) == store.MAX_LAYERS + 1
    (project / "late.txt").write_text("written while the merge waited")
    snapshots.current(project, 10)
    gate.set()
    snapshots.settle()
    snap = snapshots.current(project, 10)
    assert len(snap.layers) <= 2
    assert contents(snapshots, snap)["late.txt"]


def test_too_many_layers_are_merged_before_answering(
        snapshots, project, monkeypatch):
    monkeypatch.setattr(store, "HARD_MAX_LAYERS", 3)
    monkeypatch.setattr(store, "MAX_LAYERS", 3)
    for i in range(6):
        (project / "count.txt").write_text(str(i))
        assert len(snapshots.current(project, 10).layers) <= 3


def test_layers_a_stopped_server_left_are_swept(snapshots, project):
    snapshots.current(project, 10)
    volume = snapshots.project(project).volume
    volume.layers["half-merged"] = {}
    later = store.Snapshots(snapshots._settings)
    snap = later.current(project, 10)
    assert "half-merged" not in volume.layers
    assert contents(later, snap)["README.md"] == b"hi"


@pytest.fixture
def docker_calls(monkeypatch):
    """Replace docker with a recorder whose helper can be lost."""
    calls, state = [], {"lost": False}

    def fake(*args, timeout=120, data=None):
        calls.append(args)
        if args[0] == "exec" and state["lost"]:
            state["lost"] = False
            raise layers.LayerError("No such container")
        if args[0] == "inspect":
            raise layers.LayerError("No such object")
        return "/mnt"

    monkeypatch.setattr(layers, "docker", fake)
    return calls, state


def test_one_helper_serves_all_work_and_is_restarted_if_lost(docker_calls):
    calls, state = docker_calls
    volume = layers.Volume("v", "me", "image")
    volume.shell("true")
    volume.shell("true")
    assert [c[0] for c in calls].count("run") == 1
    state["lost"] = True
    volume.shell("true")
    assert [c[0] for c in calls].count("run") == 2
    assert [c[0] for c in calls][-1] == "exec"


def test_a_view_is_removed_after_the_caller_has_moved_on(docker_calls):
    calls, _ = docker_calls
    jobs = []
    volume = layers.Volume("v", "me", "image", jobs.append)
    with volume.view(["a"]):
        pass
    assert not [c for c in calls if c[:2] == ("volume", "rm")]
    jobs[0]()
    assert [c for c in calls if c[:2] == ("volume", "rm")]


def test_a_left_out_file_is_added_and_then_kept_up_to_date(
        snapshots, project):
    snapshots.current(project, 10)
    snap, added = snapshots.add(project, ["target/out.bin"], 10)
    assert added == ["target/out.bin"] and "target/out.bin" in snap.files
    (project / "target" / "out.bin").write_text("rebuilt")
    snap = snapshots.current(project, 10)
    assert contents(snapshots, snap)["target/out.bin"] == b"rebuilt"


def test_adding_stays_within_its_limit(snapshots, project, monkeypatch):
    monkeypatch.setattr(store, "ADD_MAX_BYTES", 3)
    snapshots.current(project, 10)
    assert snapshots.add(project, ["target"], 10)[1] == []
    assert snapshots.add(project, ["../.."], 10)[1] == []


def test_a_copy_that_takes_too_long_is_reported_then_found_ready(
        snapshots, project):
    gate = threading.Event()
    MemoryVolume.slow.wait_for_release = gate
    MemoryVolume.slow.set()
    with pytest.raises(store.NotReady, match="still being prepared"):
        snapshots.current(project, 0.05)
    MemoryVolume.slow.clear()
    gate.set()
    assert snapshots.current(project, 10).files


def test_folders_that_must_not_be_copied_are_refused(snapshots):
    for folder in (Path.home(), Path.home().parent, Path("/")):
        with pytest.raises(store.NotReady, match="too broad"):
            snapshots.current(folder, 1)


def test_a_project_over_the_limits_is_refused(snapshots, project,
                                              tmp_path):
    small = store.Snapshots(Settings(data_dir=tmp_path / "d",
                                     max_project_files=1))
    with pytest.raises(store.NotReady, match="too big"):
        small.current(project, 10)


def test_symlinks_and_large_files_are_left_out(project):
    (project / "big.bin").write_bytes(b"x" * 2_000_001)
    (project / "link").symlink_to("/etc/passwd")
    (project / "linked-dir").symlink_to("/etc")
    found = manifest.scan(project, [], manifest.Limits())
    assert sorted(found) == [".env", "README.md", "src/app.py"]


def test_a_permission_change_changes_the_hash():
    assert manifest.hash_of("a.sh", b"x", True) != manifest.hash_of(
        "a.sh", b"x", False)


def test_equal_trees_have_equal_roots_and_no_difference():
    one = tree.build({"a/b": "1", "c": "2"})
    two = tree.build({"c": "2", "a/b": "1"})
    assert one.digest == two.digest
    assert tree.diff(one, two) == tree.Diff()


def test_the_diff_walks_to_the_changed_file_only():
    old = tree.build({"a/b/c": "1", "a/d": "2", "e/f": "3"})
    new = tree.build({"a/b/c": "9", "a/d": "2", "e/f": "3"})
    assert tree.diff(old, new) == tree.Diff(written=["a/b/c"])
    assert old.folders["e"].digest == new.folders["e"].digest


def test_a_file_that_becomes_a_folder_is_written_not_deleted():
    old, new = tree.build({"x": "1"}), tree.build({"x/y": "2"})
    assert tree.diff(old, new) == tree.Diff(written=["x/y"])


def test_left_out_paths_the_command_names_are_found(project):
    have = {".env", "README.md", "src/app.py"}
    assert missing.named("cat target/out.bin README.md", project, "",
                         have) == ["target/out.bin"]
    assert missing.named("ls ../target", project, "src", have) == ["target"]
    assert missing.named("ls src /etc/hosts missing.txt", project, "",
                         have) == []


def test_left_out_paths_the_room_tried_to_open_are_found(project):
    effects = [Effect(kind="file_read", path=str(project / "target/out.bin")),
               Effect(kind="file_write", path=str(project / "target/new")),
               Effect(kind="file_read", path="/etc/hosts")]
    assert missing.opened(effects, project, set()) == ["target/out.bin"]


def test_layer_archives_mark_deletions_and_own_files_as_the_room_user():
    import io
    import tarfile
    data = layers.archive([layers.Item(path="a/b.txt", content=b"x"),
                           layers.Item(path="a/gone")])
    members = {m.name: m for m in tarfile.open(fileobj=io.BytesIO(data))}
    assert members["a"].isdir() and members["a"].uid == 65534
    assert members["a/b.txt"].uid == 65534
    assert members["a/gone"].ischr()
    assert (members["a/gone"].devmajor, members["a/gone"].devminor) == (0, 0)


def test_a_folder_does_not_drag_its_large_files_in_but_naming_one_does(
        snapshots, project):
    (project / "target" / "big.bin").write_bytes(b"x" * 2_000_001)
    snapshots.current(project, 10)
    assert snapshots.add(project, ["target"], 10)[1] == ["target/out.bin"]
    assert snapshots.add(project, ["target/big.bin"], 10)[1] == [
        "target/big.bin"]


def test_what_is_added_has_a_total_limit(snapshots, project, monkeypatch):
    monkeypatch.setattr(store, "PINNED_MAX_BYTES", 6)
    (project / "target" / "two.bin").write_text("built")
    snapshots.current(project, 10)
    assert len(snapshots.add(project, ["target/out.bin"], 10)[1]) == 1
    assert snapshots.add(project, ["target/two.bin"], 10)[1] == []
