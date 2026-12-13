# deto_client

Everything that runs next to the AI agent. Run commands from
`deto_client/py`; `make setup` does the install for you.

- `claude_code/`: the Claude Code hook (`hook.py`), and the installer
  (`cli.py`, with `settings.py`) that adds it to Claude Code's settings.
- `connection/`: how any agent integration talks to the server: config, the
  sudo/environment profile, the local spool, and the client.
- `fact_agent/`: a small optional service the server asks for facts a
  rehearsal cannot know.

Everything except `fact_agent/` uses only the Python standard library.
Tests are in `deto_client/pytest/`.

## The Claude Code hook

`make setup` runs `claude_code/cli.py install`, which merges five hook
entries into `~/.claude/settings.json` (a backup is written first, and
nothing else in the file changes). To do it by hand, from `deto_client/py`:

```
python claude_code/cli.py install [--project] [--url URL] [--token TOKEN]
python claude_code/cli.py status
python claude_code/cli.py uninstall [--project]
```

`--token` only tells the hook what to send. The server asks for a token
only when it has one of its own; `make setup TOKEN=...` sets both.

`--project` uses the current project's `.claude/settings.json` instead of
your user settings. `--url` and `--token` are saved in
`~/.detonator/config.json`, readable only by you; `DETONATOR_URL` and
`DETONATOR_TOKEN` override them.

How the hook behaves for each Claude Code event:

- `SessionStart`: asks the server to get the project's practice copy
  ready, so the first command does not wait.
- `PreToolUse`: asks the server for a verdict. ALLOW prints nothing. HOLD
  asks the person.
- `PermissionRequest`: tells the server a person was shown a prompt.
- `PostToolUse`, `PostToolUseFailure`: tell the server the call ran. For a
  web call, `PostToolUse` also sends what the agent was given, to be
  checked.

The last three never block anything. Together they let the server's ledger
say whether a person approved a held call. Any warning the server has is
shown to the person (`systemMessage`) and given to the model
(`additionalContext`).

If the server cannot be reached, the call **goes ahead** and is written to
`~/.detonator/spool.jsonl`. The next time the server answers, the spool is
uploaded and each call is recorded as "not judged".

It also sends the names (never the values) of environment variables that
look like secrets, and whether `sudo` works without a password, so the
server's rehearsal matches your machine.

Switch the hook off without editing anything: `touch ~/.detonator-off`.

If your organisation sets `allowManagedHooksOnly` in Claude Code's managed
settings, Claude Code ignores hooks you install yourself. `make status` says
when that is the case.

### Adding another agent

Add a folder beside `claude_code/` that turns the agent's events into
`connection.models.AgentCall` values and uses `DetonatorClient.judge(call)`
and `DetonatorClient.report(stage, call)`. Printing the agent's own "ask" or
"deny" output is the only agent-specific part.

## The fact agent

When a rehearsal needs something it cannot know (the variables of a compose
service, one variable from `.env`), the server asks the fact agent on the
machine where the agent works:

```
DETONATOR_ALLOWED_ROOTS=/path/to/projects make agent    # from the repo root
```

Then set `DETONATOR_FACT_AGENT_URL=http://127.0.0.1:8765` on the server. It
reads only inside the folders in `DETONATOR_ALLOWED_ROOTS` (none by
default), and never shares the value of a variable whose name looks secret.
