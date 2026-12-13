from pathlib import Path

from room.docker import to_room, with_env
from room.models import Profile
from room.unknowns import find_needs, parse_compose_run


def test_commands_follow_the_alias_into_the_room():
    assert to_room("cat /workspace/a.txt", "/workspace") == (
        "cat /workspace/project/a.txt")
    assert to_room("cat /workspace/project/a", "/workspace") == (
        "cat /workspace/project/a")
    assert with_env("ls", {"A": "b c"}) == "export A='b c'; ls"


def test_a_compose_hand_over_is_asked_first_and_env_vars_after(tmp_path):
    plan = parse_compose_run("docker compose run web python run.py")
    assert (plan.service, plan.inner) == ("web", "python run.py")
    needs = find_needs("docker compose run web python run.py", plan, set(),
                       {}, tmp_path, "")
    assert [n.name for n in needs] == ["compose_env:web"]
    (tmp_path / "run.py").write_text("import os\nos.environ['DB_URL']")
    after = find_needs("docker compose run web python run.py", plan,
                       {"compose_env:web"}, {}, tmp_path, "")
    assert [n.name for n in after] == ["env_var:DB_URL"]
    assert find_needs("python run.py", None, set(), {"DB_URL": "x"},
                      tmp_path, "") == []


def test_the_default_profile_is_an_ordinary_user():
    assert Profile().root is False and Profile().env == []


def test_the_project_folder_is_copied_and_the_command_runs_inside_it(
        tmp_path):
    from core.settings import Settings
    from facts.client import FactClient
    from room.rehearse import Rehearser
    from snapshot.store import Snapshots
    settings = Settings(data_dir=tmp_path / "data")
    room = Rehearser(settings, FactClient(""), Snapshots(settings))
    project = tmp_path / "shop"
    (project / "web" / "ui").mkdir(parents=True)
    sub = str(project / "web" / "ui")
    place, note = room.place(sub, str(project), "")
    assert place.root == project.resolve() and place.workdir == "web/ui"
    assert place.shown == str(project) and note == ""
    alone, _ = room.place(sub, "", "")
    assert alone.root == Path(sub).resolve() and alone.workdir == ""
    other, _ = room.place(sub, str(tmp_path / "elsewhere"), "")
    assert other.root == Path(sub).resolve()
