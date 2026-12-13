from pathlib import Path

from context.rules import Facts, Rule, RuleSet, When, load_rules


def facts(**kw):
    base = dict(tool="Bash", kind="shell", target="cat .env")
    return Facts(**{**base, **kw})


def test_a_pattern_rule_adds_its_sentence():
    rules = RuleSet(rules=[Rule(
        id="s", name="secret", tell="Touches credentials.",
        when=When(pattern=r"\.env"))])
    assert rules.lines(facts()) == ["Touches credentials."]
    assert rules.lines(facts(target="ls")) == []


def test_kind_and_tool_must_both_match_when_given():
    rule = Rule(id="r", name="n", tell="t",
                when=When(kinds=["file"], tools=["Read"]))
    rules = RuleSet(rules=[rule])
    assert rules.lines(facts(kind="file", tool="Read"))
    assert not rules.lines(facts(kind="file", tool="Write"))
    assert not rules.lines(facts(kind="shell", tool="Read"))


def test_effect_prefix_and_host_kind_and_placeholders():
    rules = RuleSet(assets=[{"host": "db.prod", "kind": "production"}],
                    rules=[Rule(id="n", name="net", tell="Reaches {kinds}.",
                                when=When(effects=["net_"],
                                          host_kinds=["production"]))])
    hosts = {"db.prod": rules.kind_of("db.prod")}
    got = rules.lines(facts(effects=["net_send"], hosts=hosts))
    assert got == ["Reaches db.prod is production."]
    assert not rules.lines(facts(effects=["file_write"], hosts=hosts))


def test_an_unlisted_host_is_unknown():
    assert "unknown" in RuleSet().kind_of("anything.test")


def test_no_rules_file_means_no_rules(tmp_path):
    assert load_rules("") == RuleSet()
    assert load_rules(str(tmp_path / "missing.json")) == RuleSet()


def test_the_example_rules_load():
    path = Path(__file__).parents[1] / "py" / "context" / "rules.example.json"
    assert load_rules(str(path)).rules
