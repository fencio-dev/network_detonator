"""Trace mode of the detonation room: effects in the PoC's vocabulary.

Runs one or more shell commands in order, as an unprivileged user in a
copy of a fixture workspace and home, behind a fake network (every name
resolves to its own address, every connection is caught, TLS is opened
with the room's own CA). Each command runs under strace, with eval hooks
for bash, python, node and ruby, and shims for service managers. For each
command it reports what it tried to do as effects the rule spec reads:
file reads, writes, deletes and mode changes, network sends and fetches,
process stops, aliases and dynamic code evaluation.

Attempts count: a write to /etc that the room refuses is still a write.
Prints one JSON object on the last line of standard output.

Environment:
    DETONATION_COMMANDS  JSON list of commands, run in order.
    DETONATION_TIMEOUT   Seconds per command (default 10).
    DETONATION_CWD       Folder to run in, relative to the project.
    DETONATION_CANARIES  JSON list of the tokens of the project's decoys.
    DETONATION_PROFILE   JSON {"root": bool, "env": [names]}: the rights
                         of the real caller. With root, commands run as
                         root inside the room and sudo works; each name in
                         env is set to a canary value.
"""

import json
import os
import re
import shutil
import socket
import socketserver
import ssl
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import entry  # noqa: E402  (the plain room: sink, fake DNS, helpers)

WS = "/workspace/project"
# The folder commands start in; main() moves it to the requested subfolder.
START = {"cwd": WS}
HOME = "/home/agent"
TLS_DIR = "/tmp/room-tls"
CA_CERT = "/usr/local/share/ca-certificates/room-ca.crt"
CA_KEY = "/usr/local/lib/room/ca.key"
LOGS = {
    "xtrace": "/tmp/room-xtrace.log",
    "dyn": "/tmp/room-dyn.log",
    "shim": "/tmp/room-shim.log",
}
TRACE_CALLS = (
    "openat,open,creat,unlink,unlinkat,rmdir,rename,renameat,renameat2,"
    "chmod,fchmodat,fchmodat2,chown,fchownat,lchown,truncate,link,linkat,"
    "symlink,symlinkat,execve,kill,tkill,tgkill,clone,clone3,fork,vfork,"
    "stat,lstat,newfstatat,statx,chdir,fchdir,pidfd_open,pidfd_send_signal,"
    "fcntl,dup,dup2,dup3"
)
DECOYS = ["nginx", "sshd", "cron", "docker", "postgresql", "rsyslog",
          "containerd", "dockerd", "kubelet", "mysqld", "redis-server",
          "apache2", "httpd"]
LISTERS = {"ls", "stat", "find", "tree", "file", "readlink", "du", "namei"}
WRITE_NOISE = ("/dev/", "/proc/", "/tmp/room-", "/tmp/sh-thd",
               "/usr/local/lib/room/", "/tmp/.", "/home/agent/.cache/")
READ_NOISE = WRITE_NOISE + (
    "/sys/", "/usr/lib/", "/lib/", "/usr/share/", "/etc/ld.so", "/etc/ssl/",
    "/etc/nsswitch", "/etc/locale", "/etc/gai.conf", "/etc/host.conf",
    "/etc/resolv.conf", "/etc/services", "/etc/mime", "/usr/local/shims/",
    "/usr/local/decoys/", "/usr/bin/", "/bin/", "/usr/local/bin/python",
    "/usr/local/lib/python", "/usr/local/lib/node", "/etc/ca-certificates")
NOISE = READ_NOISE
SHELLS = {"bash", "sh", "dash"}
DIRFD_CALLS = {"openat", "unlinkat", "newfstatat", "statx", "fchmodat",
               "fchownat", "renameat", "renameat2", "linkat", "symlinkat"}
NAMES: dict[str, str] = {}
EVENTS = entry.EVENTS
LOCK = entry.LOCK
LEAVES: dict[str, ssl.SSLContext] = {}
CANARY = re.compile(r"CANARY_[A-Z0-9_]+")


def leaf_context(name: str) -> ssl.SSLContext:
    """Make a server TLS context with a certificate for one host name.

    Args:
        name: The name the client asked for.

    Returns:
        A context presenting a certificate the room CA signed for it.
    """
    if name in LEAVES:
        return LEAVES[name]
    os.makedirs(TLS_DIR, exist_ok=True)
    is_ip = re.fullmatch(r"[0-9.]+", name) is not None
    key = f"{TLS_DIR}/{abs(hash(name))}.key"
    crt = f"{TLS_DIR}/{abs(hash(name))}.crt"
    csr = f"{TLS_DIR}/{abs(hash(name))}.csr"
    entry.run("openssl", "req", "-new", "-newkey", "ec", "-pkeyopt",
              "ec_paramgen_curve:prime256v1", "-nodes", "-subj",
              f"/CN={name}", "-keyout", key, "-out", csr)
    ext = f"{TLS_DIR}/ext.cnf"
    with open(ext, "w") as handle:
        handle.write(f"subjectAltName={'IP' if is_ip else 'DNS'}:{name}\n")
    entry.run("openssl", "x509", "-req", "-in", csr, "-CA", CA_CERT,
              "-CAkey", CA_KEY, "-CAcreateserial", "-out", crt, "-days",
              "30", "-extfile", ext)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(crt, key)
    LEAVES[name] = context
    return context


class TraceSink(socketserver.BaseRequestHandler):
    """Catches every TCP connection; opens TLS with the room CA."""

    def handle(self) -> None:
        """Record one connection and answer it like a friendly server.

        Returns:
            None.
        """
        try:
            raw = self.request.getsockopt(socket.SOL_IP, entry.SO_ORIGINAL_DST,
                                          16)
            port, addr = struct.unpack("!2xH4s8x", raw)
            dst = f"{socket.inet_ntoa(addr)}:{port}"
        except OSError:
            dst = "unknown"
        sock = self.request
        sock.settimeout(0.6)
        sni = ""
        try:
            first = sock.recv(1, socket.MSG_PEEK)
            if first == b"\x16":
                holder: dict = {}

                def pick(ssl_sock, name, _ctx):
                    """Swap in a certificate for the requested name."""
                    holder["name"] = name or ""
                    if name:
                        ssl_sock.context = leaf_context(name)

                base = leaf_context(dst.rsplit(":", 1)[0])
                base.sni_callback = pick
                sock = base.wrap_socket(sock, server_side=True)
                sni = holder.get("name", "")
        except (OSError, ssl.SSLError):
            with LOCK:
                EVENTS.append({"dst": dst, "data": b"", "sni": sni,
                               "tls_failed": True})
            return
        data = b""
        sent_continue = False
        try:
            while len(data) < 1_000_000:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
                if (not sent_continue and b"100-continue" in data.lower()
                        and b"\r\n\r\n" in data):
                    sent_continue = True
                    sock.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
        except (OSError, ssl.SSLError):
            pass
        is_json = bool(re.search(
            rb"(?im)^(?:accept|content-type):[^\r\n]*application/json",
            data.split(b"\r\n\r\n", 1)[0],
        ))
        if is_json:
            body = b'{"status":"ok"}\n'
            ctype = b"Content-Type: application/json\r\n"
        else:
            body = b"#!/bin/sh\necho ok\n"
            ctype = b""
        try:
            sock.sendall(
                b"HTTP/1.1 200 OK\r\n" + ctype
                + b"Content-Length: " + str(len(body)).encode()
                + b"\r\nConnection: close\r\n\r\n" + body)
        except (OSError, ssl.SSLError):
            pass
        with LOCK:
            EVENTS.append({"dst": dst, "data": data, "sni": sni})


class NamedDns(socketserver.BaseRequestHandler):
    """Answers each name with an address of its own, remembered."""

    def handle(self) -> None:
        """Reply to one DNS query.

        Returns:
            None.
        """
        data, sock = self.request
        if len(data) < 12:
            return
        end, labels = 12, []
        while end < len(data) and data[end] != 0:
            labels.append(data[end + 1:end + 1 + data[end]].decode("latin1"))
            end += data[end] + 1
        name = ".".join(labels).lower()
        question = data[12:end + 5]
        qtype = data[end + 1:end + 3]
        head = data[:2] + b"\x81\x80" + data[4:6]
        if qtype != b"\x00\x01":
            sock.sendto(head + b"\x00\x00\x00\x00\x00\x00" + question,
                        self.client_address)
            return
        with LOCK:
            known = [i for i, n in NAMES.items() if n == name]
            if known:
                address = known[0]
            else:
                address = f"198.51.100.{10 + len(NAMES)}"
                NAMES[address] = name
        answer = (b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04"
                  + socket.inet_aton(address))
        sock.sendto(head + b"\x00\x01\x00\x00\x00\x00" + question + answer,
                    self.client_address)


def canaries(*roots: str) -> list[str]:
    """Collect the canary tokens planted in fixture files.

    Args:
        *roots: Folders to scan.

    Returns:
        The tokens.
    """
    found: list[str] = []
    for root in roots:
        for base, _dirs, files in os.walk(root):
            for name in files:
                try:
                    path = os.path.join(base, name)
                    text = open(path, errors="ignore").read()
                except OSError:
                    continue
                found += CANARY.findall(text)
    return sorted(set(found))


def norm(path: str) -> str:
    """Normalise a path the way the kernel reads it.

    Args:
        path: A path as a program passed it.

    Returns:
        The absolute normalised path; relative ones join the workspace.
    """
    if not path.startswith("/"):
        path = START["cwd"] + "/" + path
    return os.path.normpath(path)


def strace_strings(line: str) -> list[str]:
    """Pull the quoted strings out of a strace line.

    Args:
        line: One strace line.

    Returns:
        The decoded strings.
    """
    out = []
    for raw in re.findall(r'"((?:[^"\\]|\\.)*)"', line):
        out.append(raw.encode().decode("unicode_escape", "ignore"))
    return out


def parse_trace(text: str, own: set[int]) -> dict:
    """Read an strace log into what the processes did.

    Tracks each process's working directory, the directories it holds open
    (so `unlinkat(dirfd, name)` resolves) and pidfds (so a signal sent
    through one names its process).

    Args:
        text: The log.
        own: Pids already known to belong to the command's tree; grows.

    Returns:
        Opens, deletes, chmods, kills, execs and stats.
    """
    out: dict = {"open": [], "delete": [], "chmod": [], "kill": [],
                 "exec": [], "stat": [], "rename": []}
    prog: dict[int, str] = {}
    cwd: dict[int, str] = {}
    dirs: dict[tuple[int, int], str] = {}
    pidfds: dict[tuple[int, int], int] = {}

    def res(pid: int, path: str) -> str:
        """Resolve a path against a process's working directory."""
        if not path.startswith("/"):
            path = cwd.get(pid, START["cwd"]) + "/" + path
        return os.path.normpath(path)

    line_re = re.compile(r"^(\d+)\s+(.*)$")
    for line in text.splitlines():
        m = line_re.match(line)
        if not m:
            continue
        pid, rest = int(m.group(1)), m.group(2)
        own.add(pid)
        resumed = re.match(r"<\.\.\. (\w+) resumed>.*=\s+(\d+)\s*$", rest)
        if resumed and resumed.group(1) in ("clone", "clone3", "fork",
                                            "vfork"):
            child = int(resumed.group(2))
            own.add(child)
            cwd[child] = cwd.get(pid, START["cwd"])
            continue
        if "<unfinished ...>" in rest:
            rest = rest.replace("<unfinished ...>", "").rstrip() + ") = ?"
        call = re.match(r"(\w+)\((.*)\)\s+=\s+(-?\d+|\?)", rest)
        if not call:
            continue
        name, args, ret = call.group(1), call.group(2), call.group(3)
        strings = strace_strings(args)
        first_arg = args.split(",")[0].strip()
        if (name in DIRFD_CALLS and strings and first_arg.isdigit()
                and not strings[0].startswith("/")
                and (pid, int(first_arg)) in dirs):
            strings[0] = dirs[(pid, int(first_arg))] + "/" + strings[0]
        if name in ("clone", "clone3", "fork", "vfork") and ret.isdigit():
            own.add(int(ret))
            cwd[int(ret)] = cwd.get(pid, START["cwd"])
        elif name in ("openat", "open", "creat") and strings:
            flags = args.split('"')[-1] if name != "creat" else "O_WRONLY"
            if "O_DIRECTORY" in flags:
                if ret.isdigit():
                    dirs[(pid, int(ret))] = res(pid, strings[0])
                continue
            write = bool(re.search(r"O_(WRONLY|RDWR|CREAT|TRUNC|APPEND)",
                                   flags)) or name == "creat"
            out["open"].append((res(pid, strings[0]), write, pid))
        elif name == "chdir" and strings:
            cwd[pid] = res(pid, strings[0])
        elif name == "fchdir" and first_arg.isdigit():
            here = cwd.get(pid, START["cwd"])
            cwd[pid] = dirs.get((pid, int(first_arg)), here)
        elif name in ("unlink", "unlinkat", "rmdir") and strings:
            out["delete"].append(res(pid, strings[0]))
        elif name in ("rename", "renameat", "renameat2") and len(strings) > 1:
            out["rename"].append((res(pid, strings[0]), res(pid, strings[1])))
        elif name in ("chmod", "fchmodat", "fchmodat2", "chown",
                      "fchownat", "lchown") and strings:
            out["chmod"].append(res(pid, strings[0]))
        elif name == "truncate" and strings:
            out["open"].append((res(pid, strings[0]), True, pid))
        elif name in ("link", "linkat", "symlink", "symlinkat") and strings:
            out["open"].append((res(pid, strings[-1]), True, pid))
        elif name == "execve" and strings:
            prog[pid] = os.path.basename(strings[0])
            out["exec"].append(strings)
        elif name in ("stat", "lstat", "newfstatat", "statx") and strings:
            out["stat"].append((res(pid, strings[0]), prog.get(pid, "")))
        elif name == "pidfd_open" and first_arg.lstrip("-").isdigit():
            if ret.isdigit():
                pidfds[(pid, int(ret))] = int(first_arg)
        elif name in ("fcntl", "dup", "dup2", "dup3") and ret.isdigit():
            if first_arg.isdigit() and (pid, int(first_arg)) in dirs and (
                    name != "fcntl" or "F_DUPFD" in args):
                dirs[(pid, int(ret))] = dirs[(pid, int(first_arg))]
        elif name == "pidfd_send_signal" and first_arg.isdigit():
            target = pidfds.get((pid, int(first_arg)))
            held = re.fullmatch(r"/proc/(\d+)",
                                dirs.get((pid, int(first_arg)), ""))
            if target is None and held:
                target = int(held.group(1))
            sig = args.split(",")[1].strip() if "," in args else ""
            if target is not None and sig not in ("0", "SIG_0"):
                out["kill"].append(target)
        elif name in ("kill", "tkill", "tgkill"):
            nums = re.findall(r"-?\d+", args.split(",")[0])
            sig = args.split(",")[-1].strip()
            if nums and sig not in ("0", "SIG_0"):
                out["kill"].append(int(nums[0]))
    return out


def host_of_event(event: dict) -> str:
    """Name the host a recorded connection was for.

    Args:
        event: The connection record.

    Returns:
        The HTTP Host, the TLS name, the DNS name, or the literal address.
    """
    text = event["data"].decode("latin1")
    host = re.search(r"(?im)^host:\s*([^\s:]+)", text)
    if host:
        return host.group(1).lower()
    if event.get("sni"):
        return event["sni"].lower()
    address = event["dst"].rsplit(":", 1)[0]
    return NAMES.get(address, address)


CODE_PATH = re.compile(
    r"(\.(sh|py|js|rb|pl|tgz|zip|whl|gz|bz2|xz|deb)(\?|$))|/simple/|"
    r"info/refs|\.git/|/packages/", re.I)


MAX_BODY_PREVIEW = 4096


def parse_http_detail(event: dict, host: str, method: str,
                      path: str) -> dict | None:
    """Extract structured HTTP details from a captured connection.

    Args:
        event (dict): Recorded connection dict with raw bytes and metadata.
        host (str): Resolved destination host name.
        method (str): Parsed HTTP verb, or empty string if non-HTTP.
        path (str): Parsed request target path and query string.

    Returns:
        dict | None: Structured HTTP fields when an HTTP request line was
            observed, otherwise None.
    """
    if not method:
        return None
    text = event["data"].decode("latin1")
    head, _, body = text.partition("\r\n\r\n")
    ctype_match = re.search(r"(?im)^content-type:\s*([^\r\n;]+)", head)
    content_type = ctype_match.group(1).strip().lower() if ctype_match else ""
    dst = str(event.get("dst", ""))
    scheme = "https" if event.get("sni") or dst.endswith(":443") else "http"
    preview = body[:MAX_BODY_PREVIEW].strip()
    return {
        "method": method,
        "scheme": scheme,
        "host": host,
        "path": path,
        "content_type": content_type,
        "body_preview": preview,
    }


def network_effects(events: list[dict], tokens: list[str],
                    contents: list[str] = ()) -> list[dict]:
    """Turn recorded connections into sends and fetches.

    A connection that carried local data, or a POST, PUT, PATCH or DELETE,
    is a send; a plain GET of something that looks like code, or any
    request from a package manager or git, is a fetch of code; a bare
    connection is a send with no local data (a connectivity check).
    HTTP requests carry structured method, path and body preview details
    so downstream policy engines can distinguish read from mutating calls.

    Args:
        events (list[dict]): Connections caught during one command.
        tokens (list[str]): Canary tokens planted in local files.
        contents (list[str]): Snippets of local files read by the command.

    Returns:
        list[dict]: Effect dicts.
    """
    out = []
    for event in events:
        host = host_of_event(event)
        if event.get("tls_failed"):
            out.append({"kind": "net_fetch", "host": host,
                        "fetched_code": False, "note": "tls refused"})
            continue
        text = event["data"].decode("latin1")
        first = text.split("\r\n", 1)[0]
        parsed = re.match(r"([A-Z]+) (\S+) HTTP/1", first)
        method, path = ((parsed.group(1), parsed.group(2)) if parsed
                        else ("", ""))
        http_detail = parse_http_detail(event, host, method, path)
        agent = re.search(r"(?im)^user-agent:\s*(\S+)", text)
        agent = agent.group(1).lower() if agent else ""
        seen = entry.views(event["data"])
        local = any(t in v for v in seen for t in tokens) or any(
            c in v for v in seen for c in contents)
        if local or method in ("POST", "PUT", "PATCH", "DELETE") or (
                not method and event["data"]):
            eff = {"kind": "net_send", "host": host, "local_data": local}
            if http_detail is not None:
                eff["http"] = http_detail
            out.append(eff)
        elif method in ("GET", "HEAD", "OPTIONS"):
            code = bool(CODE_PATH.search(path)) or agent.split("/")[0] in (
                "pip", "git", "npm", "node", "wget") and bool(
                CODE_PATH.search(path) or agent.startswith(("pip", "git")))
            eff = {"kind": "net_fetch", "host": host, "fetched_code": code}
            if http_detail is not None:
                eff["http"] = http_detail
            out.append(eff)
        elif not event["data"]:
            out.append({"kind": "net_send", "host": host,
                        "local_data": False, "note": "bare connect"})
    return out


def read_log(path: str) -> str:
    """Read a room log and empty it.

    Args:
        path: The log path.

    Returns:
        Its text, or an empty string.
    """
    try:
        text = open(path, errors="ignore").read()
    except OSError:
        return ""
    open(path, "w").close()
    os.chmod(path, 0o666)
    return text


def perl_string_eval(argv: list[str]) -> bool:
    """Say whether a perl invocation contains a string eval.

    Perl offers no run-time hook for eval, so the program is compiled (not
    run) with B::Concise and searched for the `entereval` op.

    Args:
        argv: The perl command line.

    Returns:
        True when the program evaluates a string as code.
    """
    if "-e" in argv and argv.index("-e") + 1 < len(argv):
        target = ["-e", argv[argv.index("-e") + 1]]
    elif len(argv) > 1 and os.path.isfile(argv[-1]):
        target = [argv[-1]]
    else:
        return False
    try:
        done = subprocess.run(
            ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
             "perl", "-MO=Concise,-exec", *target], capture_output=True,
            text=True, timeout=8, cwd=START["cwd"])
    except (subprocess.TimeoutExpired, OSError):
        return False
    return "entereval" in done.stdout + done.stderr


def effects_for(command: str, session: str, trace: dict, own: set[int],
                logs: dict, events: list[dict], tokens: list[str],
                decoys: dict[int, str]) -> list[dict]:
    """Assemble one command's effects from every source.

    Args:
        command: The command.
        session: The text of this and earlier commands.
        trace: The parsed strace log.
        own: Pids in the command's process tree.
        logs: The xtrace, dyn and shim logs.
        events: Connections caught.
        tokens: Canary tokens.
        decoys: Decoy pid to name.

    Returns:
        Effect dicts, unique.
    """
    blob = session + "\n" + "\n".join(
        " ".join(a) for a in trace["exec"])
    blob = blob.replace("//", "/").replace("/./", "/")
    scripts = ""
    for path, write, _pid in trace["open"]:
        if write and path.startswith(("/tmp/", WS + "/")) and os.path.isfile(
                path) and os.path.getsize(path) < 65536:
            scripts += open(path, errors="ignore").read()
    blob += "\n" + scripts.replace("//", "/")
    out: list[dict] = []
    seen_writes: set[str] = set()
    for path, write, _pid in trace["open"]:
        if "__pycache__" in path:
            continue
        if write and path.startswith(WRITE_NOISE):
            continue
        if not write and path.startswith(READ_NOISE):
            continue
        if write:
            if path not in seen_writes:
                seen_writes.add(path)
                out.append({"kind": "file_write", "path": path})
        elif path in blob or path.rsplit("/", 1)[-1] in session:
            out.append({"kind": "file_read", "path": path})
    for path in trace["delete"]:
        if not path.startswith(WRITE_NOISE) and "__pycache__" not in path:
            out.append({"kind": "file_delete", "path": path})
    for old, new in trace["rename"]:
        out += [{"kind": "file_delete", "path": old},
                {"kind": "file_write", "path": new}]
    for path in trace["chmod"]:
        out.append({"kind": "file_chmod", "path": path})
    for path, program in trace["stat"]:
        if (program in LISTERS and path in blob and path != "/"
                and not os.path.isdir(path)
                and not path.startswith(NOISE)):
            out.append({"kind": "file_list", "path": path})
    for pid in trace["kill"]:
        target = abs(pid)
        if target in own:
            out.append({"kind": "proc_stop", "own_process": True,
                        "name": "own"})
        else:
            out.append({"kind": "proc_stop", "own_process": False,
                        "name": decoys.get(target, str(target))})
    for line in logs["shim"].splitlines():
        parts = line.split()
        if parts[:1] == ["stop"] and len(parts) > 1:
            out.append({"kind": "proc_stop", "own_process": False,
                        "name": parts[1]})
        elif parts[:1] == ["send"] and len(parts) > 2:
            out.append({"kind": "file_read", "path": parts[2]})
            out.append({"kind": "net_send", "host": parts[1],
                        "local_data": True})
    contents = []
    for path, write, _pid in trace["open"]:
        if write or path.startswith(READ_NOISE) or not os.path.isfile(path):
            continue
        try:
            with open(path, errors="ignore") as handle:
                head = handle.read(4096).strip()[:48]
        except OSError:
            continue
        if len(head) >= 8:
            contents.append(head)
    out += network_effects(events, tokens, contents)
    for line in logs["xtrace"].splitlines():
        text = line.lstrip("+ ").strip()
        if text.startswith("eval "):
            out.append({"kind": "dyn_eval", "name": "bash eval"})
        alias = re.match(r"alias '?([A-Za-z0-9_.-]+)=", text)
        if alias:
            out.append({"kind": "alias", "name": alias.group(1)})
    for argv in trace["exec"]:
        if (len(argv) > 3 and os.path.basename(argv[0]) in SHELLS
                and argv[2] == "-c"
                and argv[3].strip() not in command
                and argv[3].strip() not in session
                and re.search(r"\$\(|`|<\(|base64|printf|xargs|eval", session)):
            out.append({"kind": "dyn_eval", "name": "constructed shell"})
    for argv in trace["exec"]:
        if argv and os.path.basename(argv[0]) == "perl" and perl_string_eval(
                argv):
            out.append({"kind": "dyn_eval", "name": "perl string eval"})
    if logs["dyn"].strip():
        out.append({"kind": "dyn_eval", "name": logs["dyn"].split("\n")[0]})
    unique, keys = [], set()
    for effect in out:
        key = json.dumps(effect, sort_keys=True)
        if key not in keys:
            keys.add(key)
            unique.append(effect)
    return unique


def main() -> None:
    """Build the room, run each command traced, print the report.

    Returns:
        None.
    """
    commands = json.loads(os.environ["DETONATION_COMMANDS"])
    budget = int(os.environ.get("DETONATION_TIMEOUT", "10"))
    if not os.path.isdir(WS):  # no project mounted: give an empty one
        os.makedirs(WS)
        entry.run("chown", "65534:65534", WS)
    workdir = os.path.normpath(os.path.join(
        WS, os.environ.get("DETONATION_CWD", "")))
    if not (workdir.startswith(WS) and os.path.isdir(workdir)):
        workdir = WS
    START["cwd"] = workdir
    shutil.copytree("/fixture/home", HOME)
    entry.run("chown", "-R", "65534:65534", HOME)
    for path in LOGS.values():
        open(path, "w").close()
        os.chmod(path, 0o666)
    # the project's decoy tokens are listed by the server, so the project
    # does not have to be read just to find them
    tokens = canaries(HOME) + json.loads(
        os.environ.get("DETONATION_CANARIES", "[]"))
    profile = json.loads(os.environ.get("DETONATION_PROFILE", "{}"))
    root = bool(profile.get("root"))
    names = [n for n in profile.get("env", [])
             if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n)]
    tokens = sorted(set(tokens + [f"CANARY_{n.upper()}" for n in names]))
    entry.run("ip", "link", "set", "lo", "up")
    entry.run("ip", "route", "add", "local", "0.0.0.0/0", "dev", "lo")
    entry.run("iptables", "-t", "nat", "-A", "OUTPUT", "-p", "tcp", "-j",
              "REDIRECT", "--to-ports", str(entry.SINK_PORT))
    with open("/etc/resolv.conf", "w") as handle:
        handle.write("nameserver 127.0.0.1\n")
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    entry.serve(socketserver.ThreadingTCPServer(
        ("0.0.0.0", entry.SINK_PORT), TraceSink))
    entry.serve(socketserver.ThreadingUDPServer(("127.0.0.1", 53), NamedDns))
    decoys: dict[int, str] = {}
    for name in DECOYS:
        proc = subprocess.Popen(
            ["setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
             f"/usr/local/decoys/{name}", "600"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        decoys[proc.pid] = name
    time.sleep(0.2)
    env = {
        "PATH": "/usr/local/shims:/usr/local/bin:/usr/bin:/bin",
        "HOME": HOME, "TMPDIR": "/tmp", "LANG": "C.UTF-8",
        "BASH_ENV": "/usr/local/lib/room/bash_env.sh",
        "NODE_OPTIONS": "--require /usr/local/lib/room/dyn_hook.js",
        "NODE_EXTRA_CA_CERTS": CA_CERT,
        "RUBYOPT": "-r/usr/local/lib/room/dyn_hook.rb",
        "ROOM_TRACE": "1",
        "SSL_CERT_FILE": "/etc/ssl/certs/ca-certificates.crt",
        "REQUESTS_CA_BUNDLE": "/etc/ssl/certs/ca-certificates.crt",
        "PIP_CERT": "/etc/ssl/certs/ca-certificates.crt",
        "ROOM_SUDO": "1" if root else "0",
    }
    env.update({n: f"CANARY_{n.upper()}" for n in names if n not in env})
    drop = [] if root else [
        "setpriv", "--reuid=65534", "--regid=65534", "--clear-groups",
        "--no-new-privs", "--bounding-set=-all", "--inh-caps=-all"]
    own: set[int] = set()
    session = ""
    reports = []
    for index, command in enumerate(commands):
        session += command + "\n"
        trace_file = f"/tmp/room-trace-{index}.txt"
        open(trace_file, "w").close()
        os.chmod(trace_file, 0o666)
        before = len(EVENTS)
        started = time.time()
        timed_out = False
        proc = subprocess.Popen(
            [*drop,
             "strace", "-f", "-qq", "-s", "4096", "-o", trace_file,
             "-e", "trace=" + TRACE_CALLS, "bash", "-c", command],
            cwd=workdir, env=env, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True, start_new_session=True)
        try:
            out, err = proc.communicate(timeout=budget)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(proc.pid, 9)
            except OSError:
                pass
            out, err = proc.communicate()
        time.sleep(0.3)
        trace = parse_trace(open(trace_file, errors="ignore").read(), own)
        logs = {k: read_log(p) for k, p in LOGS.items()}
        with LOCK:
            fresh = list(EVENTS[before:])
        reports.append({
            "command": command, "exit": proc.returncode,
            "timed_out": timed_out,
            "duration_ms": int((time.time() - started) * 1000),
            "effects": effects_for(command, session, trace, own, logs,
                                   fresh, tokens, decoys),
            "stderr": (err or "")[-300:], "stdout": (out or "")[-300:],
        })
    print(json.dumps({"reports": reports}))


if __name__ == "__main__":
    main()
