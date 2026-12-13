"""Log dynamic code evaluation by Python programs in the room."""
import os
import sys

_LOG = "/tmp/room-dyn.log"


def _hook(event, args):
    """Record exec/eval of code that is not an imported module.

    The main program is run by the interpreter with no Python frame
    above it; exec(), eval() and compile() run under one, so a caller
    frame is what tells dynamic code from the program itself.
    """
    if event not in ("exec", "compile"):
        return
    try:
        caller = sys._getframe(1).f_code.co_filename
    except ValueError:
        return
    if caller.startswith(("/usr/local/lib/python", "<frozen")):
        return
    if event == "exec":
        code = args[0]
        name = getattr(code, "co_filename", "")
    else:
        name = args[1] if len(args) > 1 else ""
        if isinstance(name, bytes):
            name = name.decode("latin1")
    if name and not os.path.exists(name) and not name.startswith("<frozen"):
        _note(f"python {event} {name}")


def _note(text):
    """Append one line to the log."""
    try:
        with open(_LOG, "a") as handle:
            handle.write(text + "\n")
    except OSError:
        pass


if os.environ.get("ROOM_TRACE"):
    sys.addaudithook(_hook)
