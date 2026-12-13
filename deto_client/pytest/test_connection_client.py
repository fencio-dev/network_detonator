import stat

from connection.config import load_config, save_config
from connection.models import AgentCall
from connection.profile import can_sudo, caller_profile
from connection.spool import Spool


def test_the_spool_is_readable_only_by_its_owner(tmp_path):
    path = tmp_path / "spool.jsonl"
    path.write_text("")
    path.chmod(0o644)  # as an earlier version left it
    Spool(path).add(AgentCall(tool="Bash", input={}), "down")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_a_long_backlog_is_sent_a_few_at_a_time(tmp_path):
    spool = Spool(tmp_path / "spool.jsonl")
    for i in range(45):
        spool.add(AgentCall(tool="Bash", input={"n": i}), "down")
    sent = []
    spool.flush(sent.append)
    assert [r["input"]["n"] for r in sent] == list(range(20))
    spool.flush(sent.append)
    spool.flush(sent.append)
    assert len(sent) == 45 and not (tmp_path / "spool.jsonl").exists()


def test_settings_come_from_the_environment_then_the_saved_file(tmp_path):
    env = {"DETONATOR_HOME": str(tmp_path)}
    assert load_config(env).url == "http://127.0.0.1:8800"
    save_config({"url": "http://saved:1/", "token": "tok"}, env)
    assert load_config(env).url == "http://saved:1"
    assert load_config(env).token == "tok"
    assert load_config({**env, "DETONATOR_URL": "http://env:2"}).url == (
        "http://env:2")
    mode = stat.S_IMODE((tmp_path / "config.json").stat().st_mode)
    assert mode == 0o600


def test_saving_one_setting_keeps_the_others(tmp_path):
    env = {"DETONATOR_HOME": str(tmp_path)}
    save_config({"url": "http://a"}, env)
    save_config({"token": "t"}, env)
    assert (load_config(env).url, load_config(env).token) == ("http://a", "t")


def test_sudo_is_asked_once_and_then_cached(tmp_path):
    cache = tmp_path / "sudo.json"
    asked = []

    def run():
        asked.append(1)
        return True
    assert can_sudo(cache, run, now=1000.0) is True
    assert can_sudo(cache, run, now=1001.0) is True
    assert len(asked) == 1
    assert can_sudo(cache, run, now=1000.0 + 11 * 60) is True
    assert len(asked) == 2


def test_only_names_of_secret_looking_variables_are_sent_never_values(
        tmp_path):
    env = {"PATH": "/bin", "MY_API_KEY": "real-value", "DB_URL": "x"}
    profile = caller_profile(tmp_path / "sudo.json", env, lambda: False)
    assert profile == {"root": False, "env": ["DB_URL", "MY_API_KEY"]}
    assert "real-value" not in str(profile)


def test_a_report_never_raises_even_with_no_server(client_for):
    client_for("http://127.0.0.1:9").report(
        "executed", AgentCall(tool="Bash", input={}))
