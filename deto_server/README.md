# deto_server

The core of the system. `make setup` at the repository root installs and
starts it. By hand, from `deto_server/py`:

```
uvicorn service.app:app --port 8800
```

Two scripts sit beside `py/`:

- `run.sh` runs the server in the foreground. `make start` and the login
  service both run this.
- `autostart.sh` sets the server up to start at login: a launchd agent on
  macOS, a systemd user unit on Linux, no root needed. `make setup` calls it;
  `autostart.sh print` shows what it would write.

## What each directory is for

- `actions/`: Describe any tool call as one `Action` (tool, origin, kind,
  verb, target, payload) using `catalog.json`. A new tool or MCP server is a
  line of data, not a handler.
- `room/`: Rehearse a shell command in a throwaway Docker container and read
  back its effects. `image/` is the container's source.
- `snapshot/`: The practice copy of each project: what is left out
  (`rules`), the scan and hashes (`manifest`), the Merkle tree (`tree`),
  the layers and views in Docker (`layers`), and keeping it current
  (`store`).
- `context/`: Facts that need no room (a file's location, a remote call), the
  owner's rules, and the session history.
- `connectors/`: The contract with decision services (`Evidence` out,
  `ConnectorAnswer` back) and how answers combine.
- `web/`: Fetching a page for the raw check, with hidden-text notes.
- `ledger/`: An append-only record of every call and who it is attributed to.
- `facts/`: Asking the client's fact agent for what a rehearsal cannot know.
- `service/`: The HTTP API, one router per endpoint group.
- `core/`: Settings, flags (`gflags.py`), the pipeline (`detonator.py`),
  the check of web results (`results.py`) and shared models.

## How one call is judged

1. `actions/` turns `{tool, input}` into an `Action`. Shell commands,
   file tools, web tools and MCP tools all become the same shape.
2. Context is collected by kind:
   - **shell**: rehearsed in the room (up to `max_runs` times, asking the
     fact agent for missing variables between runs);
   - **network**: judged on the address or search text alone; what it
     returns is checked after it ran (below);
   - **file / remote / unknown**: described in plain sentences.
3. Your rules (`context/rules.example.json`) add sentences, such as "the
   destination is production".
4. The evidence goes to each connector. Only **deciders** can cause a
   HOLD; **observers** are recorded.
5. Everything is written to the session's trace file and the verdict
   returned.

## How a web result is checked

`core/results.py`. The agent's own `WebFetch` or `WebSearch` runs.

1. **after**: the hook reports the result. The deciders get an `Evidence`
   with `stage: "after"` and the text in `result`. With a connector set up,
   commands in the text are rehearsed first. The model waits for this.
2. **raw**: only for `WebFetch`, and only with `gflags.WEB_RAW_CHECK` on.
   The page is fetched again from the server, in the background, and sent
   with `stage: "raw"`, its hidden-text notes and command rehearsals.

A HOLD cannot undo the call, so it becomes a notice: the person sees it and
the model is given it. The result still reaches the model. A raw-check
notice goes out with the session's next hook. Notices are held in memory, so
a restart drops any not yet delivered (the trace keeps them).

## HTTP API

- `POST /judge`: `{tool, input, user?, cwd?, session?, tool_use?, alias?,
  profile?}` returns `{decision, reason, call, external, notices}`.
- `POST /report`: `{stage, tool, input, session?, tool_use?, mode?,
  result?}` where stage is `prompted`, `executed` or `unjudged`. Completes
  the trace and returns `{matched, notices}`; never changes a verdict. An
  executed web call with a `result` is checked.
- `POST /prepare`: `{cwd, project_dir?}`. An agent session has opened;
  start making the project's practice copy. Returns at once.
- `GET /health`: Liveness.

`notices` are warnings about web results, to show the person and give the
model.

## Settings (environment)

The login service that `make setup` installs does **not** see variables set
in your shell. To use any setting below, stop it and run the server
yourself: `make stop`, then `DETONATOR_...=... deto_server/run.sh`.

- `DETONATOR_ROOM_IMAGE`: Room image
  (Default: `network-detonator-room:latest`)
- `DETONATOR_ROOM_BUDGET_S`: Seconds a rehearsal may run (Default: 10)
- `DETONATOR_MAX_RUNS`: Rehearsals per call when facts are missing (Default:
  3)
- `DETONATOR_DATA_DIR`: Trace files, under `traces/` (Default:
  `~/.detonator`)
- `DETONATOR_RETENTION_DAYS`: Days a trace file is kept after its last
  write; 0 keeps them forever (Default: 30)
- `DETONATOR_RULES`: Your context rules (JSON) (Default: none)
- `DETONATOR_CATALOG`: Your tool catalog (JSON) (Default: built-in)
- `DETONATOR_CONNECTORS` / `_FILE`: Connector setup (JSON) (Default: none)
- `DETONATOR_FACT_AGENT_URL` / `_TOKEN`: The client's fact agent (Default:
  none)
- `DETONATOR_TOKEN`: Bearer token callers must send (Default: the one saved
  by `make setup TOKEN=...` in `<data dir>/token`, else none)
- `DETONATOR_WORKSPACES`: For a server that is not on the agent's machine:
  `suffix=path;suffix=path`, server-side copies to rehearse in
  (Default: none)
- `DETONATOR_DEFAULT_WORKSPACE`: The copy used when no folder matches
  (Default: none)
- `DETONATOR_PREPARE_WAIT_S`: Seconds a call waits for the practice copy
  (Default: 5)
- `DETONATOR_MAX_PROJECT_FILES` / `_MB`: Limits of a practice copy
  (Default: 100000 files, 2000 MB)
- `DETONATOR_FETCH_ALLOW_HOSTS`: Private hosts the web gateway may fetch
  (Default: none)

## Connectors

```json
[{"name": "reviewer", "url": "http://127.0.0.1:8810/evidence",
  "role": "decider", "scope": "all", "timeout_s": 10, "on_error": "allow"}]
```

- `role`: `decider` (its HOLD holds the call) or `observer` (recorded
  only). Default `observer`.
- `on_error`: what an unreachable decider counts as, `allow` (recorded) or
  `hold`. Default `allow`.
- With no decider connected, every call is allowed and recorded.
- `scope`: `all` or `rehearsed`. A `rehearsed` connector is not sent web
  results.

A decision service is any HTTP service that receives `POST <url>` with an
`Evidence` document (`connectors/models.py`: tool, kind, verb, target,
payload, cwd, the rehearsal's effects, session history, context sentences)
and answers `{"decision": "ALLOW"|"HOLD", "reasons": [...]}` (optionally
`"scores": {...}`). A DENY is read as HOLD. It can be written in any
language, and nothing ships with the repo yet.

## The room

A rehearsal runs the command in a fresh container: no network of its own, a
recorder that catches every connection (TLS included), `strace`, hooks for
shell, python, node and ruby code evaluation, and shims for `sudo` and
service managers.

It sees the project through a throwaway view of the practice copy (see
`snapshot/`).

While the server runs, each project in use has one idle helper container
(`detonator-...-helper`) that writes its layers. Stopping the server removes
it.

It also copies the **caller's rights**, passed as `profile` on `/judge`:

- `root`: the caller can use sudo without a password. The room then runs as
  root (inside the throwaway container) and `sudo` works; otherwise it does
  not.
- `env`: names of the caller's variables. Each is set to a canary value.

Secret-looking files are decoys with the same name and place, and the home
folder is filled with decoy credentials. If a canary appears in outgoing
traffic the effect is marked `local_data`.

Build the image with `make room`.

## Traces and the ledger

One file per agent session, one JSON object per line, appended as things
happen:

```
<data dir>/traces/<project>/<session id>.jsonl
```

`<project>` is the folder name Claude Code uses for the session's own
transcript (the hook sends it). Without one it is the working folder with
every character that is not a letter or digit turned into `-`. Calls
with no session go to `_no-session.jsonl`.

Every line has: `v` (format version, 1), `type`, `ts` (UTC), `sessionId`,
`cwd`, `tool`, `tool_use_id` (the same id as in Claude Code's transcript),
`call` (the detonator's id) and `tag` (`identity` and `status` after this
line). For a call, read the last line with its `call`.

- `type: "call"`, one per judged call:
  - `user`, `action` (`origin`, `kind`, `verb`, `target`, `payload`,
    `truncated`), `input_sha256`
  - `profile`: `root` (sudo without a password) and `env` (variable names)
  - `rehearsal`: `rehearsed`, `exit`, `ms`, `runs`, `effects` (`kind`,
    `host`, `path`, `local_data`), `stderr`, `notes`, `asked`, and
    `snapshot` (`root_hash`, `files`, `written`, `deleted`, `fetched`);
    `null` when nothing was rehearsed
  - `context`, `history` (how many earlier calls were given)
  - `connectors`: each one's `source`, `role`, `decision`, `reasons`,
    `scores`, `error`, `ms`
  - `decision`, `reason`
  - `timings`: `total_ms`, `context_ms`, `connectors_ms`
- `type: "result"`: a web result was checked: `stage` (`after` or `raw`),
  `context`, `connectors`, `decision`, `reason` and `web` (`pages`,
  `content_chars`, `content_sha256`).
- `type: "prompted"`: a person was shown a permission prompt.
- `type: "executed"`: the call ran (`mode`, `failed`).
- `type: "unjudged"`: it ran while the server was down (`action`, `error`).

Commands and payloads are cut to 2 KB, the contents written to a
secret-looking file are not kept, and web results are stored only as a
length and a hash. Commands are otherwise written as typed: a secret typed
into a command is in the trace. Folders and files are readable only by you.

The tag is derived by one function (`ledger/tags.py`) from recorded facts:

| Situation | Tag |
|-----------|-----|
| ALLOW | A, allowed |
| HOLD, a person was prompted, then it ran | U, approved |
| HOLD, prompted, did not run | A, held |
| HOLD, no prompt seen, ran | A, unconfirmed |
| Ran while the server was unreachable | A, not_judged |

Reports are matched to calls by the agent's tool-use id, or by session, tool
and a hash of the whole input, oldest first, within ten minutes. After a
restart that memory is rebuilt from the recently written files.

## Known limits

- The room is Linux. It copies sudo and environment names, not the
  caller's user id or groups.
- Only calls that reach the server are judged. A tool the agent runs
  without a hook is not.
- `PostToolUseFailure` is handled but has not been verified against a real
  Claude Code run.
- The raw check does not render JavaScript, read PDFs, or pass bot
  protection. It is a second request, so the page it sees can differ from
  the one the agent saw.
- The identity tag is evidence, not proof; see [SECURITY.md](../SECURITY.md).
