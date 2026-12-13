# One command per machine:   make setup
#
# It installs the server and the Claude Code hook, builds the rehearsal room,
# and starts the detonator now and at every login. Needs Python 3.10+ and
# Docker. Run `make help` for the other commands.
#
# `make -n <target>` only prints what would run. Keep it that way: never
# put a side effect on a recipe line that also mentions $(MAKE), because make
# runs those lines even with -n.

SHELL := /bin/bash
.DEFAULT_GOAL := help

PYTHON     ?= python3
VENV       ?= $(CURDIR)/.venv
PY         ?= $(VENV)/bin/python
PORT       ?= 8800
DATA       ?= $(HOME)/.detonator
ROOM       ?= network-detonator-room
AUTOSTART  ?= 1
# only from the command line: a TOKEN in your shell is something else
ifneq ($(origin TOKEN),command line)
override TOKEN :=
endif
export TOKEN

URL       := http://127.0.0.1:$(PORT)
# changes whenever anything in the room image's sources changes
MARK       = detonator.source
ROOM_SOURCE = $(shell find deto_server/py/room/image -type f \
                | sort | xargs cat | shasum | cut -c1-12)
CLAUDE     = "$(PY)" deto_client/py/claude_code/cli.py
AUTO       = deto_server/autostart.sh
export PY PORT
export DETONATOR_DATA_DIR := $(DATA)

.PHONY: help setup check deps room client service start stop restart status \
        logs uninstall clean-cache dev test lint agent

help:
	@echo "make setup      install everything and start the detonator"
	@echo "make status     is it running, is the hook installed"
	@echo "make start|stop|restart|logs"
	@echo "make uninstall  remove the hook and the login service (data kept)"
	@echo "make clean-cache  delete the practice copies kept in Docker"
	@echo "make dev        add the test and lint tools"
	@echo "make test|lint"
	@echo ""
	@echo "options: PORT=8800  AUTOSTART=0 (no login service)  TOKEN=..."

setup: check deps room client service
	@echo ""
	@echo "Done. The detonator is running at $(URL)."
	@echo "Start Claude Code as usual; every tool call now goes through it."
	@echo "Traces: $(DATA)/traces/    Check anything with: make status"

check:
	@$(PYTHON) -c 'import sys; sys.exit(sys.version_info < (3, 10))' \
	  || { echo "Python 3.10+ is needed (set PYTHON=/path/to/python3)"; exit 1; }
	@docker info >/dev/null 2>&1 \
	  || { echo "Docker is not running. Start it and run make setup again."; exit 1; }
	@echo "Prerequisites: ok"

deps:
	@if [ "$(PY)" = "$(VENV)/bin/python" ]; then \
	  [ -x "$(PY)" ] || $(PYTHON) -m venv "$(VENV)"; \
	  "$(PY)" -m pip install --quiet -r deto_server/py/requirements.txt \
	    && echo "Server dependencies: installed in $(VENV)"; \
	else echo "Using $(PY) for the server"; fi

room:
	@if [ "$$(docker image inspect -f '{{index .Config.Labels "$(MARK)"}}' \
	    $(ROOM) 2>/dev/null)" = "$(ROOM_SOURCE)" ]; then \
	  echo "Room image: up to date"; \
	else docker build -t $(ROOM) --label $(MARK)=$(ROOM_SOURCE) \
	  deto_server/py/room/image; fi

# the hook keeps the token it sends; the server reads its own copy at start
client:
	@if [ -n "$$TOKEN" ]; then mkdir -p "$(DATA)" \
	  && (umask 077; printf '%s\n' "$$TOKEN" >"$(DATA)/token") \
	  && chmod 600 "$(DATA)/token"; fi
	@$(CLAUDE) install --url $(URL) $${TOKEN:+--token "$$TOKEN"}

service:
	@if [ "$(AUTOSTART)" = "1" ] && $(AUTO) print >/dev/null 2>&1; then \
	  $(AUTO) install && echo "Login service: installed (starts at every login)"; \
	fi
	@$(MAKE) --no-print-directory restart

wait:
	@for i in $$(seq 1 40); do \
	  curl -s --noproxy '*' $(URL)/health >/dev/null && exit 0; sleep 0.5; done; \
	  echo "The server did not start. See: make logs"; exit 1

start:
	@mkdir -p "$(DATA)"
	@if curl -s --noproxy '*' $(URL)/health >/dev/null; then \
	  echo "Already running at $(URL)"; \
	elif $(AUTO) installed 2>/dev/null; then $(AUTO) start; \
	else nohup deto_server/run.sh >>"$(DATA)/server.log" 2>&1 & \
	  echo $$! >"$(DATA)/server.pid"; fi
	@$(MAKE) --no-print-directory wait && echo "Running at $(URL)"

stop:
	@if $(AUTO) installed 2>/dev/null; then $(AUTO) stop; fi
	@if [ -f "$(DATA)/server.pid" ]; then \
	  pid=$$(cat "$(DATA)/server.pid"); kill $$pid 2>/dev/null; \
	  for i in 1 2 3 4 5 6 7 8 9 10; do kill -0 $$pid 2>/dev/null || break; \
	    sleep 0.5; done; kill -9 $$pid 2>/dev/null; rm -f "$(DATA)/server.pid"; fi
	@for i in $$(seq 1 30); do \
	  curl -s --noproxy '*' -m 1 $(URL)/health >/dev/null || break; \
	  sleep 0.5; done
	@if curl -s --noproxy '*' -m 1 $(URL)/health >/dev/null; then \
	  echo "Something is still answering at $(URL)"; exit 1; fi
	@echo "Stopped"

restart: stop start

status:
	@if curl -s --noproxy '*' $(URL)/health >/dev/null; then \
	  echo "server:        running at $(URL)"; \
	else echo "server:        NOT running (calls are allowed and recorded locally)"; fi
	@if $(AUTO) installed 2>/dev/null; then echo "login service: installed"; \
	else echo "login service: not installed"; fi
	@$(CLAUDE) status

logs:
	@tail -n 50 "$(DATA)/server.log"

uninstall:
	-@$(CLAUDE) uninstall
	-@$(AUTO) uninstall
	-@$(MAKE) --no-print-directory stop
	-@$(MAKE) --no-print-directory clean-cache
	@echo "Removed the hook and the login service. Data kept in $(DATA)."

clean-cache:
	@cd deto_server/py && "$(PY)" -m snapshot.clean

dev:
	"$(PY)" -m pip install --quiet -r requirements-dev.txt

test:
	"$(PY)" -m pytest -q

lint:
	"$(PY)" -m ruff check deto_server deto_client
	cd deto_server/py && "$(PY)" -m mypy --strict \
	  --explicit-package-bases --exclude image .
	cd deto_client/py && "$(PY)" -m mypy --strict --explicit-package-bases .

agent:
	cd deto_client/py && "$(PY)" -m uvicorn fact_agent.app:app --port 8765
