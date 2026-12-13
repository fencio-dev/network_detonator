import json

from actions.normalise import normalise


def describe(tool, tool_input, catalog):
    return normalise(tool, tool_input, catalog)


def test_bash_is_a_shell_execute(catalog):
    a = describe("Bash", {"command": "ls -la"}, catalog)
    assert (a.kind, a.verb, a.target) == ("shell", "execute", "ls -la")


def test_file_tools_are_files_with_a_verb(catalog):
    read = describe("Read", {"file_path": "/a/b"}, catalog)
    write = describe("Write", {"file_path": "/a/b", "content": "x"}, catalog)
    edit = describe("Edit", {"file_path": "/a/b", "new_string": "y"}, catalog)
    assert (read.kind, read.verb, read.target) == ("file", "read", "/a/b")
    assert (write.kind, write.verb, write.payload) == ("file", "write", "x")
    assert (edit.kind, edit.verb, edit.payload) == ("file", "write", "y")


def test_web_tools_are_network_reads(catalog):
    fetch = describe("WebFetch", {"url": "https://x.test"}, catalog)
    search = describe("WebSearch", {"query": "cats"}, catalog)
    assert (fetch.kind, fetch.target) == ("network", "https://x.test")
    assert (search.kind, search.target) == ("network", "cats")


def test_mcp_tools_are_remote_and_the_verb_comes_from_the_name(catalog):
    get = describe("mcp__splunk__search_events", {"q": "x"}, catalog)
    put = describe("mcp__github__create_issue", {"t": "x"}, catalog)
    run = describe("mcp__shell__do_thing", {}, catalog)
    assert (get.kind, get.verb, get.origin) == ("remote", "read",
                                                "mcp:splunk")
    assert (put.kind, put.verb) == ("remote", "write")
    assert (run.kind, run.verb) == ("remote", "execute")
    assert get.target == "mcp__splunk__search_events"
    assert json.loads(get.payload) == {"q": "x"}


def test_any_vendor_is_covered_without_a_handler(catalog):
    a = describe("mcp__somevendor__list_rows", {"table": "t"}, catalog)
    assert (a.kind, a.verb) == ("remote", "read")


def test_an_unmatched_tool_is_unknown_but_still_described(catalog):
    a = describe("Strange", {"x": 1}, catalog)
    assert (a.kind, a.verb, a.target) == ("unknown", "execute", "Strange")
    assert json.loads(a.payload) == {"x": 1}


def test_a_missing_field_falls_back_to_the_next_one(catalog):
    a = describe("Grep", {"pattern": "TODO"}, catalog)
    assert a.target == "TODO"
