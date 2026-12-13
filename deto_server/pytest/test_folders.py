from core.settings import Settings
from room.folders import choose_folder, mapping


def test_the_agents_own_folder_is_used_as_is(tmp_path):
    got = choose_folder(str(tmp_path), Settings())
    assert got.folder == tmp_path and got.note == ""


def test_no_folder_means_an_empty_one_with_no_note():
    got = choose_folder("", Settings())
    assert got.folder is None and got.note == ""


def test_a_folder_not_on_the_server_maps_to_its_copy(tmp_path):
    copy = tmp_path / "shop-copy"
    copy.mkdir()
    settings = Settings(workspaces=f"shop={copy}")
    got = choose_folder("/Users/ann/work/shop", settings)
    assert got.folder == copy and "not on this server" in got.note


def test_an_unmapped_folder_uses_the_default_then_an_empty_one(tmp_path):
    default = tmp_path / "default"
    default.mkdir()
    got = choose_folder("/nowhere/x", Settings(default_workspace=str(default)))
    assert got.folder == default
    nothing = choose_folder("/nowhere/x", Settings())
    assert nothing.folder is None and "empty folder" in nothing.note


def test_mapping_reads_pairs():
    assert mapping("a=/x; b=/y;junk") == {"a": "/x", "b": "/y"}
