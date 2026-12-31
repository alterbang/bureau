"""Elevated command helper for Windows and its client.

Runs as a standalone script (`python -I root_helper.py serve|run|stop`), so it
only uses the standard library. Both ends prove that they know a random key,
stored in the user profile, before any request is accepted on the loopback.
"""

import hashlib
import hmac
import json
import os
import secrets
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path


HOST = "127.0.0.1"
STATE_NAME = "root_helper.json"
AUTH_TIMEOUT = 10
MAX_FRAME = 1024 * 1024
CHUNK = 64 * 1024
OUTPUT, ERRORS, MESSAGE = b"o", b"e", b"m"
WINDOWS = sys.platform == "win32"


class AuthenticationError(OSError):
    """The other end does not know the key."""


def receive_exactly(connection, size):
    data = bytearray()
    while len(data) < size:
        chunk = connection.recv(size - len(data))
        if not chunk:
            raise EOFError("connection closed")
        data += chunk
    return bytes(data)


def send_frame(connection, kind, data):
    connection.sendall(kind + struct.pack("!I", len(data)) + data)


def receive_frame(connection):
    header = receive_exactly(connection, 5)
    size = struct.unpack("!I", header[1:])[0]
    if size > MAX_FRAME:
        raise OSError("frame too large")
    return header[:1], receive_exactly(connection, size)


def send_message(connection, message):
    send_frame(connection, MESSAGE, json.dumps(message).encode())


def receive_message(connection):
    kind, data = receive_frame(connection)
    message = json.loads(data) if kind == MESSAGE else None
    if not isinstance(message, dict):
        raise OSError("unexpected frame")
    return message


def authenticate(connection, key, *, server):
    """Prove the key to each other without sending it."""
    own = secrets.token_bytes(32)
    connection.sendall(own)
    other = receive_exactly(connection, 32)
    nonces = own + other if server else other + own

    def proof(role):
        return hmac.new(bytes.fromhex(key), role + nonces, hashlib.sha256).digest()

    # The server answers second: an impostor learns nothing from it.
    if not server:
        connection.sendall(proof(b"client"))
    if not hmac.compare_digest(
        receive_exactly(connection, 32), proof(b"client" if server else b"server"),
    ):
        raise AuthenticationError("wrong key")
    if server:
        connection.sendall(proof(b"server"))


def connect(port, key, timeout=AUTH_TIMEOUT):
    connection = socket.create_connection((HOST, port), timeout)
    try:
        authenticate(connection, key, server=False)
    except EOFError as exc:
        connection.close()
        raise AuthenticationError("connection refused by the helper") from exc
    except BaseException:
        connection.close()
        raise
    return connection


def listen():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if WINDOWS:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind((HOST, 0))
        listener.listen()
    except BaseException:
        listener.close()
        raise
    return listener


def kill_tree(process):
    if WINDOWS:
        taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
        subprocess.run(
            [str(taskkill), "/T", "/F", "/PID", str(process.pid)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


class Helper:
    def __init__(self, key, seconds):
        self.key = key
        self.deadline = None if seconds is None else time.monotonic() + seconds
        self.stopping = threading.Event()
        self.closed = threading.Event()
        self.kill = threading.Event()
        self.listener = listen()
        self.port = self.listener.getsockname()[1]

    def remaining(self):
        return None if self.deadline is None else max(0, self.deadline - time.monotonic())

    def serve(self):
        """Accept requests until the deadline; started commands may finish."""
        with self.listener:
            while not self.stopping.is_set() and self.remaining() != 0:
                self.listener.settimeout(min(0.5, self.remaining() or 0.5))
                try:
                    connection, _address = self.listener.accept()
                except TimeoutError:
                    continue
                connection.settimeout(AUTH_TIMEOUT)
                threading.Thread(target=self._handle, args=(connection,)).start()
        self.closed.set()

    def _handle(self, connection):
        with connection:
            try:
                authenticate(connection, self.key, server=True)
                request = receive_message(connection)
                connection.settimeout(None)
                if self.remaining() == 0:
                    return
                if request.get("op") == "status":
                    send_message(connection, {"remaining": self.remaining()})
                elif request.get("op") == "stop":
                    if request.get("kill"):
                        self.kill.set()
                    self.stopping.set()
                    self.closed.wait()
                    send_message(connection, {"stopped": True})
                elif request.get("op") == "run":
                    self._run(connection, request)
            except (OSError, EOFError, ValueError):
                # The client is gone or is not one of ours.
                return

    def _run(self, connection, request):
        options = (
            {"creationflags": subprocess.CREATE_NO_WINDOW}
            if WINDOWS else {"start_new_session": True}
        )
        try:
            process = subprocess.Popen(
                request["argv"], cwd=request["cwd"], env=request["env"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, **options,
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            send_message(connection, {"error": str(exc)})
            return
        write_lock = threading.Lock()
        active = {}

        def forward(kind, stream):
            try:
                while data := os.read(stream.fileno(), CHUNK):
                    active[kind] = float("inf")
                    with write_lock:
                        send_frame(connection, kind, data)
                    active[kind] = time.monotonic()
            except (OSError, ValueError):
                pass
            finally:
                stream.close()

        def watch():
            # The client sends nothing more: any event means that it left.
            try:
                connection.recv(1)
            except OSError:
                pass
            if process.poll() is None:
                kill_tree(process)

        pumps = {
            kind: threading.Thread(target=forward, args=(kind, stream), daemon=True)
            for kind, stream in ((OUTPUT, process.stdout), (ERRORS, process.stderr))
        }
        watcher = threading.Thread(target=watch, daemon=True)
        for thread in (*pumps.values(), watcher):
            thread.start()
        while process.poll() is None:
            if self.kill.is_set():
                kill_tree(process)
            try:
                process.wait(0.1)
            except subprocess.TimeoutExpired:
                continue
        # A background grandchild may keep the pipes open: stop once they are quiet.
        ended = time.monotonic()
        for kind, thread in pumps.items():
            while thread.is_alive() and (
                time.monotonic() - max(ended, active.get(kind, 0)) < 1
            ):
                thread.join(0.05)
        with write_lock:
            send_message(connection, {"exit": process.returncode})
        # Let the client receive the exit status before closing with a recv pending.
        connection.shutdown(socket.SHUT_WR)
        watcher.join(1)


def serve(pending):
    request = json.loads(Path(pending).read_text(encoding="utf-8"))
    helper = Helper(request["key"], request["seconds"])
    # Without Bureau's confirmation nobody would know how to stop this process.
    with connect(request["port"], request["key"]) as bureau:
        send_message(bureau, {"port": helper.port})
        receive_message(bureau)
    helper.serve()
    return 0


def call(state, request, timeout=AUTH_TIMEOUT):
    with connect(state["port"], state["key"], timeout) as connection:
        send_message(connection, request)
        return receive_message(connection)


def load_state(path):
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if (not isinstance(state, dict) or not isinstance(state.get("port"), int)
            or not isinstance(state.get("key"), str)):
        raise ValueError("invalid helper state")
    return state


def run(state, argv):
    if not argv:
        print("Usage: bureau-root <program> [arguments]", file=sys.stderr)
        return 2
    program = shutil.which(argv[0])
    if program is None:
        print(f"bureau-root: program not found: {argv[0]}", file=sys.stderr)
        return 127
    try:
        connection = connect(state["port"], state["key"]) if state else None
    except OSError:
        connection = None
    if connection is None:
        print(
            "bureau-root: root access is not active; the user can enable it "
            "with /root in Bureau", file=sys.stderr,
        )
        return 1
    with connection:
        connection.settimeout(None)
        send_message(connection, {
            "op": "run", "argv": [os.path.abspath(program), *argv[1:]],
            "cwd": os.getcwd(), "env": dict(os.environ),
        })
        while True:
            try:
                kind, data = receive_frame(connection)
            except (OSError, EOFError):
                print("bureau-root: connection lost", file=sys.stderr)
                return 1
            if kind in (OUTPUT, ERRORS):
                stream = (sys.stdout if kind == OUTPUT else sys.stderr).buffer
                stream.write(data)
                stream.flush()
                continue
            message = json.loads(data)
            if "error" in message:
                print(f"bureau-root: {message['error']}", file=sys.stderr)
                return 126
            return message["exit"]


def main(arguments):
    command, *rest = arguments
    if command == "serve":
        return serve(*rest)
    state = load_state(Path(os.environ["LOCALAPPDATA"]) / "Bureau" / STATE_NAME)
    if command == "stop":
        if state:
            try:
                call(state, {"op": "stop", "kill": True})
            except (ConnectionRefusedError, AuthenticationError):
                pass
        return 0
    if command == "run":
        return run(state, rest)
    raise SystemExit(f"unknown command: {command}")


if __name__ == "__main__":
    code = main(sys.argv[1:])
    if WINDOWS:
        # Windows exit codes are unsigned; sys.exit only takes a C long.
        code = struct.unpack("i", struct.pack("I", code & 0xFFFFFFFF))[0]
    sys.exit(code)
