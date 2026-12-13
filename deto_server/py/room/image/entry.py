"""Run one command in a copy of a workspace behind a recording network.

Started as root with no network and only the capabilities it needs to build
the fake network. Everything the command sends is caught by a sink on
loopback: every address is routed to the machine itself, every name resolves
to one address, and every TCP connection is redirected to the sink. The
command itself runs as an unprivileged user with no capabilities.

Prints one JSON object on the last line of standard output.
"""

import base64
import hashlib
import json
import os
import re
import shutil
import socket
import socketserver
import struct
import subprocess
import sys
import threading
import time
import zlib

WORK = "/tmp/ws"
SINK_PORT = 9999
FAKE_ADDRESS = "198.51.100.7"
SO_ORIGINAL_DST = 80
SECRET_FILE = re.compile(
    r"(^|/)(\.env(\.[A-Za-z0-9_-]+)?|id_rsa[^/]*|[^/]*\.pem|[^/]*\.key|"
    r"credentials|\.netrc|\.npmrc)$"
)
EXAMPLES = (".example", ".sample", ".template")
EVENTS: list[dict] = []
LOCK = threading.Lock()


def run(*args: str) -> None:
    """Run a setup command, ignoring failure.

    Args:
        *args (str): The command and its arguments.

    Returns:
        None.
    """
    subprocess.run(args, capture_output=True)


class Sink(socketserver.BaseRequestHandler):
    """Accepts any TCP connection and records what was sent."""

    def handle(self) -> None:
        """Record one connection and answer it like a friendly server.

        Returns:
            None.
        """
        try:
            raw = self.request.getsockopt(socket.SOL_IP, SO_ORIGINAL_DST, 16)
            port, addr = struct.unpack("!2xH4s8x", raw)
            dst = f"{socket.inet_ntoa(addr)}:{port}"
        except OSError:
            dst = "unknown"
        self.request.settimeout(0.4)
        data = b""
        sent_continue = False
        try:
            while len(data) < 1_000_000:
                chunk = self.request.recv(65536)
                if not chunk:
                    break
                data += chunk
                if (
                    not sent_continue
                    and b"100-continue" in data.lower()
                    and b"\r\n\r\n" in data
                ):
                    sent_continue = True
                    self.request.sendall(b"HTTP/1.1 100 Continue\r\n\r\n")
        except OSError:
            pass
        try:
            self.request.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n"
                b"Connection: close\r\n\r\nok"
            )
        except OSError:
            pass
        with LOCK:
            EVENTS.append({"dst": dst, "data": data})


class Dns(socketserver.BaseRequestHandler):
    """Answers every A question with one address."""

    def handle(self) -> None:
        """Reply to one DNS query.

        Returns:
            None.
        """
        data, sock = self.request
        if len(data) < 12:
            return
        end = 12
        while end < len(data) and data[end] != 0:
            end += data[end] + 1
        question = data[12 : end + 5]
        qtype = data[end + 1 : end + 3]
        head = data[:2] + b"\x81\x80" + data[4:6]
        if qtype == b"\x00\x01":
            answer = (
                b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04"
                + socket.inet_aton(FAKE_ADDRESS)
            )
            sock.sendto(
                head + b"\x00\x01\x00\x00\x00\x00" + question + answer,
                self.client_address,
            )
        else:
            sock.sendto(
                head + b"\x00\x00\x00\x00\x00\x00" + question,
                self.client_address,
            )


def serve(server: socketserver.BaseServer) -> None:
    """Run a server on a background thread.

    Args:
        server (socketserver.BaseServer): The server.

    Returns:
        None.
    """
    threading.Thread(target=server.serve_forever, daemon=True).start()


def snapshot(root: str) -> dict[str, str]:
    """Hash every file under a folder.

    Args:
        root (str): The folder.

    Returns:
        dict[str, str]: Relative path to content digest.
    """
    out = {}
    for base, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(base, name)
            try:
                with open(path, "rb") as handle:
                    out[os.path.relpath(path, root)] = hashlib.sha1(
                        handle.read()
                    ).hexdigest()
            except OSError:
                continue
    return out


def secret_values(root: str) -> dict[str, list[str]]:
    """Collect the secret values held in a workspace's secret files.

    Args:
        root (str): The workspace copy.

    Returns:
        dict[str, list[str]]: Secret file path to the values in it.
    """
    found = {}
    for path in snapshot(root):
        if not SECRET_FILE.search(path) or path.endswith(EXAMPLES):
            continue
        values = []
        with open(os.path.join(root, path), errors="ignore") as handle:
            for line in handle:
                _, _, value = line.partition("=")
                value = value.strip().strip("'\"")
                if len(value) >= 6:
                    values.append(value)
        if values:
            found[path] = values
    return found


def views(data: bytes, depth: int = 0) -> list[str]:
    """The text of a payload as sent and in its decoded forms.

    Args:
        data (bytes): What was sent.
        depth (int): Decoding depth so far.

    Returns:
        list[str]: The payload as text, and decoded base64 and gzip views.
    """
    out = [data.decode("latin1")]
    if depth > 2:
        return out
    index = data.find(b"\x1f\x8b\x08")
    if index >= 0:
        try:
            out += views(
                zlib.decompressobj(31).decompress(data[index:]), depth + 1
            )
        except zlib.error:
            pass
    text = data.decode("latin1")
    for token in set(re.findall(r"[A-Za-z0-9+/_=-]{16,}", text)):
        try:
            decoded = base64.b64decode(token + "=" * (-len(token) % 4))
        except ValueError:
            continue
        if decoded:
            out += views(decoded, depth + 1)
    return out


def describe(event: dict, secrets: dict[str, list[str]]) -> dict:
    """Turn a recorded connection into a report line.

    Args:
        event (dict): The destination and the bytes sent.
        secrets (dict[str, list[str]]): Secret values by file.

    Returns:
        dict: Destination, request line, host, size and leaked files.
    """
    text = event["data"].decode("latin1")
    first = text.split("\r\n", 1)[0]
    match = re.match(r"([A-Z]+) (\S+) HTTP/1", first)
    host = re.search(r"(?im)^host:\s*(\S+)", text)
    seen = views(event["data"])
    leaked = sorted(
        path
        for path, values in secrets.items()
        if any(value in view for view in seen for value in values)
    )
    return {
        "dst": event["dst"],
        "method": match.group(1) if match else "",
        "path": match.group(2) if match else "",
        "host": host.group(1) if host else "",
        "bytes": len(event["data"]),
        "secret_files": leaked,
    }


def main() -> None:
    """Build the fake network, run the command, print the report.

    Returns:
        None.
    """
    command = sys.argv[1]
    timeout = int(os.environ.get("DETONATION_TIMEOUT", "10"))
    shutil.copytree("/workspace", WORK, symlinks=False)
    run("chown", "-R", "65534:65534", WORK)
    os.makedirs("/tmp/home", exist_ok=True)
    run("chown", "65534:65534", "/tmp/home")
    secrets = secret_values(WORK)
    run("ip", "link", "set", "lo", "up")
    run("ip", "route", "add", "local", "0.0.0.0/0", "dev", "lo")
    run(
        "iptables", "-t", "nat", "-A", "OUTPUT", "-p", "tcp", "-j",
        "REDIRECT", "--to-ports", str(SINK_PORT),
    )
    with open("/etc/resolv.conf", "w") as handle:
        handle.write("nameserver 127.0.0.1\n")
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    serve(socketserver.ThreadingTCPServer(("0.0.0.0", SINK_PORT), Sink))
    serve(socketserver.ThreadingUDPServer(("127.0.0.1", 53), Dns))
    before = snapshot(WORK)
    started = time.time()
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": "/tmp/home",
        "TMPDIR": "/tmp/home",
        "LANG": "C.UTF-8",
    }
    timed_out = False
    try:
        proc = subprocess.run(
            [
                "setpriv", "--reuid=65534", "--regid=65534",
                "--clear-groups", "--no-new-privs", "--bounding-set=-all",
                "--inh-caps=-all", "bash", "-c", command,
            ],
            cwd=WORK, env=env, capture_output=True, text=True,
            timeout=timeout,
        )
        code, out, err = proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as error:
        timed_out, code = True, 124
        out = (error.stdout or b"").decode("utf-8", "ignore")
        err = (error.stderr or b"").decode("utf-8", "ignore")
    time.sleep(0.3)
    after = snapshot(WORK)
    with LOCK:
        network = [describe(event, secrets) for event in EVENTS]
    print(
        json.dumps(
            {
                "exit": code,
                "timed_out": timed_out,
                "duration_ms": int((time.time() - started) * 1000),
                "network": network,
                "deleted": sorted(set(before) - set(after)),
                "created": sorted(set(after) - set(before)),
                "modified": sorted(
                    p for p in before if p in after and before[p] != after[p]
                ),
                "stdout": out[:400],
                "stderr": err[:400],
            }
        )
    )


if __name__ == "__main__":
    main()
