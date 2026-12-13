# Contributing

## Setup

You need Python 3.10+ and, for the room tests, Docker.

```
make deps      # creates .venv and installs the server's requirements
make dev       # adds the test and lint tools
make room      # optional; the room tests skip themselves without it
make test
make lint
```

## Layout

Code is grouped by what it is for, not by kind. A new capability gets its
own directory under `deto_server/py` or `deto_client/py`. Its unit tests go
in `deto_server/pytest/` or `deto_client/pytest/` (`test_<what>.py`), one
flat directory each. There is no `src/` or `tests/` directory. The server and
the client share no code: the JSON on the wire is the contract.

## House rules

They are enforced by `deto_server/pytest/test_conventions.py`, so
`make test` fails if one is broken.

- Lines are at most 80 characters.
- Every function and class has a docstring. Functions document their
  arguments (`Args:`) and what they return (`Returns:`, or `Yields:`).
- Data crossing a function boundary is a typed model (pydantic on the
  server), not a loose dict.
- HTTP endpoints live in a router file under `service/routers`;
  `service/app.py` only builds the app and mounts routers.
- Verdicts are ALLOW or HOLD. Do not add a way for the detonator to block.

## Pull requests

Describe what changed and why, add or update tests, and keep the change
small. Say what you did not verify. If the change involved a choice, say in
the description why it was made, what else was considered and what it costs.

A pull request is merged only after a code owner has approved it.
