"""Trasporto JSON-RPC locale condiviso dai runtime a processi separati."""

import asyncio
import codecs
import json
import threading
import uuid

from bureau.core.service_result import LocalizedError, LocalizedRuntimeError, LocalizedTimeoutError


class JsonRpcManager:
    def __init__(self, *, logger, provider_name, host):
        self.logger = logger
        self.provider_name = provider_name
        self.host = host
        self.lock = threading.RLock()
        self.startup_lock = threading.RLock()
        self.write_lock = None
        self.process = None
        self.reader = None
        self.stderr_reader = None
        self.pending = {}
        self.events = {}
        self.loaded = set()
        self.pending_threads = set()
        self.blocked_sessions = set()
        self.turns = {}
        self.generation = str(uuid.uuid4())
        self.failure = None
        self.closing = False

    def start(self):
        with self.startup_lock:
            self.initialize()

    async def spawn(self, command, *, env=None):
        process = await asyncio.create_subprocess_exec(
            *command, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        self.process = process
        self.write_lock = asyncio.Lock()
        self.reader = asyncio.create_task(self.read(process))
        self.stderr_reader = asyncio.create_task(self.read_stderr(process))

    async def send_async(self, message):
        lock = self.write_lock
        if lock is None:
            raise LocalizedRuntimeError("rpc.runtimeUnavailable", {"provider": self.provider_name})
        async with lock:
            process = self.process
            if process is None or process.returncode is not None:
                raise LocalizedRuntimeError("rpc.runtimeUnavailable", {"provider": self.provider_name})
            process.stdin.write((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))
            await process.stdin.drain()

    def send(self, message):
        return self.host.run(lambda: self.send_async(message), timeout=30)

    async def call_async(self, method, params, timeout=60):
        request_id = str(uuid.uuid4())
        response = asyncio.get_running_loop().create_future()
        with self.lock:
            self.pending[request_id] = response
        try:
            await self.send_async({"id": request_id, "method": method, "params": params})
            try:
                message = await asyncio.wait_for(response, timeout)
            except TimeoutError as exc:
                raise LocalizedTimeoutError(
                    "rpc.timeout", {"provider": self.provider_name, "method": method},
                ) from exc
            if isinstance(message.get("_bureau_failure"), LocalizedError):
                raise message["_bureau_failure"]
            if "error" in message:
                raise RuntimeError(message["error"]["message"])
            return message["result"]
        finally:
            with self.lock:
                self.pending.pop(request_id, None)

    def call(self, method, params, timeout=60, start=True):
        if start:
            self.start()
        return self.host.run(lambda: self.call_async(method, params, timeout), timeout=None)

    def deliver_response(self, target, message):
        if isinstance(target, asyncio.Future):
            if not target.done():
                target.set_result(message)
        else:
            target.put_nowait(message)

    async def lines(self, stream):
        pending = bytearray()
        while chunk := await stream.read(65536):
            pending.extend(chunk)
            while True:
                index = pending.find(b"\n")
                if index < 0:
                    break
                line = bytes(pending[:index])
                del pending[:index + 1]
                yield line.decode("utf-8")
        if pending:
            yield pending.decode("utf-8")

    async def read_stderr(self, process):
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        while chunk := await process.stderr.read(4096):
            text = decoder.decode(chunk)
            if text.strip():
                self.logger.warning("%s: %s", self.provider_name, text.rstrip()[:2000])
        text = decoder.decode(b"", final=True)
        if text.strip():
            self.logger.warning("%s: %s", self.provider_name, text.rstrip()[:2000])

    def pages(self, method, params):
        cursor = None
        while True:
            result = self.call(method, {**params, "cursor": cursor, "limit": 100})
            yield from result["data"]
            cursor = result.get("nextCursor")
            if not cursor:
                return

    async def close_async(self):
        process = self.process
        if process is None:
            return
        if process.returncode is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(process.wait(), 10)
        except TimeoutError:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await asyncio.wait_for(process.wait(), 10)
        if self.reader is not None:
            await self.reader
        if self.stderr_reader is not None:
            await self.stderr_reader
        if process.stdin is not None:
            process.stdin.close()
            await process.stdin.wait_closed()
        with self.lock:
            self.process = None
            self.reader = self.stderr_reader = self.write_lock = None
            self.loaded.clear()
            self.pending_threads.clear()
            self.blocked_sessions.clear()
            self.generation = str(uuid.uuid4())
            self.failure = None

    def close(self):
        with self.startup_lock:
            with self.lock:
                self.closing = True
                process = self.process
            if process is not None:
                self.host.run(self.close_async, timeout=30)
