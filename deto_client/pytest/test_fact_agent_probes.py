from fact_agent.models import ProbeRequest
from fact_agent.probes import answer_probe, parse_dotenv


def test_the_agent_shares_facts_but_never_secret_values(tmp_path):
    (tmp_path / ".env").write_text("DB_PASSWORD=hunter2\nREGION=eu")
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n  web:\n    environment:\n"
        "      DB_PASSWORD: ${DB_PASSWORD}\n      REGION: ${REGION}\n")
    allowed = [tmp_path.resolve()]
    got = answer_probe(ProbeRequest(kind="compose_env", key="web",
                                    cwd=str(tmp_path)), allowed)
    assert got.ok and got.env["REGION"] == "eu"
    assert got.env["DB_PASSWORD"] == "CANARY_DB_PASSWORD"
    assert got.redacted == ["DB_PASSWORD"]
    one = answer_probe(ProbeRequest(kind="env_var", key="DB_PASSWORD",
                                    cwd=str(tmp_path)), allowed)
    assert "hunter2" not in one.model_dump_json()


def test_the_agent_refuses_folders_outside_its_roots(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    got = answer_probe(ProbeRequest(kind="env_var", key="X", cwd=str(other)),
                       [(tmp_path / "mine").resolve()])
    assert not got.ok and "not readable" in got.reason
    assert not answer_probe(ProbeRequest(kind="shell", key="x", cwd="/"),
                            []).ok


def test_dotenv_parsing_skips_comments():
    assert parse_dotenv("# c\nA=1\nB = two\n") == {"A": "1", "B": "two"}


def test_a_missing_variable_or_service_is_reported(tmp_path):
    (tmp_path / ".env").write_text("A=1")
    (tmp_path / "docker-compose.yml").write_text("services: {}")
    allowed = [tmp_path.resolve()]
    assert not answer_probe(ProbeRequest(
        kind="env_var", key="B", cwd=str(tmp_path)), allowed).ok
    assert not answer_probe(ProbeRequest(
        kind="compose_env", key="web", cwd=str(tmp_path)), allowed).ok
