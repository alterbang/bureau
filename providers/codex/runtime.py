"""Management of the Codex app-server process and JSON-RPC protocol."""

import asyncio
import json
import os
import time

from bureau.core.service_result import LocalizedError, LocalizedRuntimeError, LocalizedTimeoutError
from providers.jsonrpc import JsonRpcManager


class CodexManager(JsonRpcManager):
    """Connessione JSON-RPC locale; nessun prompt viene ritentato."""

    def __init__(self, *, command, home, available, thread_options, logger,
                 abort_confirmation_timeout, human_job_timeout, host, generated_images):
        super().__init__(logger=logger, provider_name="Codex", host=host)
        self.command = command
        self.home = home
        self.generated_images = generated_images
        self.available = available
        self.thread_options = thread_options
        self.abort_confirmation_timeout = abort_confirmation_timeout
        self.human_job_timeout = human_job_timeout

    def generated_image(self, chat_id, item, timestamp=None):
        if item.get("status") != "completed" or item.get("failure"):
            return None
        return self.generated_images.message(
            chat_id, encoded=item.get("result"), source=item.get("savedPath"),
            root=self.home() / "generated_images", timestamp=timestamp,
            prompt=item.get("revisedPrompt"),
        )

    def initialize(self):
        with self.lock:
            if self.closing:
                raise LocalizedRuntimeError("provider.codex.error.closing")
            if self.failure:
                raise self.failure
            if self.process is not None:
                if self.process.returncode is not None:
                    raise LocalizedRuntimeError("provider.codex.error.terminated")
                return
            if not self.available():
                raise LocalizedRuntimeError("provider.codex.status.cliMissing")
        self.host.run(lambda: self.spawn(
            [self.command(), "app-server", "--listen", "stdio://"],
            env={**os.environ, "CODEX_HOME": str(self.home())},
        ), timeout=30)
        try:
            self.call("initialize", {
                "clientInfo": {"name": "bureau", "title": "Bureau", "version": "1.0.0"},
            }, start=False)
            self.send({"method": "initialized", "params": {}})
        except (OSError, RuntimeError, TimeoutError):
            self.close()
            raise

    async def read(self, process):
        try:
            async for line in self.lines(process.stdout):
                message = json.loads(line)
                if "method" not in message and "id" in message:
                    with self.lock:
                        target = self.pending.get(message["id"])
                    if target:
                        self.deliver_response(target, message)
                    continue
                params = message.get("params") or {}
                with self.lock:
                    target = self.events.get(params.get("threadId"))
                    if target and message["method"] == "turn/started":
                        self.turns[params["threadId"]] = params["turn"]["id"]
                    elif target and message["method"] == "turn/completed":
                        self.turns.pop(params["threadId"], None)
                if "id" in message:
                    detail = f"Richiesta interattiva Codex non supportata: {message['method']}"
                    await self.send_async({"id": message["id"], "error": {"code": -32601, "message": detail}})
                    if target:
                        target.put_nowait({"method": "bureau/error", "params": {
                            "failure": LocalizedRuntimeError(
                                "provider.codex.error.unsupportedRequest",
                                {"method": message["method"]},
                            ),
                        }})
                    else:
                        self.logger.error(detail)
                elif target:
                    target.put_nowait(message)
        except (OSError, ValueError, RuntimeError):
            self.logger.exception("Connessione Codex interrotta")
        finally:
            with self.lock:
                self.failure = LocalizedRuntimeError("provider.codex.error.connectionLost")
                for target in self.pending.values():
                    self.deliver_response(target, {"_bureau_failure": self.failure})
                for target in self.events.values():
                    target.put_nowait({"method": "bureau/error", "params": {"failure": self.failure}})

    def new_thread(self, cwd):
        if self.call("account/read", {}).get("account") is None:
            raise LocalizedRuntimeError("provider.codex.status.notAuthenticated")
        result = self.call("thread/start", self.thread_options("agent", cwd))
        thread_id = result["thread"]["id"]
        with self.lock:
            self.loaded.add(thread_id)
            self.pending_threads.add(thread_id)
        return thread_id

    def interrupt(self, chat_id):
        with self.lock:
            turn_id = self.turns.get(chat_id)
        if not turn_id:
            raise LocalizedRuntimeError("provider.codex.error.abortNotReady")
        self.call("turn/interrupt", {"threadId": chat_id, "turnId": turn_id},
                  timeout=self.abort_confirmation_timeout)

    async def stream_events(self, args, prompt):
        events = asyncio.Queue()
        with self.lock:
            if args.chat_id in self.blocked_sessions:
                raise LocalizedRuntimeError("provider.codex.error.uncertain")
            if args.chat_id in self.events:
                raise LocalizedRuntimeError("provider.codex.error.sessionBusy")
            self.events[args.chat_id] = events
        submitted = False
        finished = False
        try:
            options = self.thread_options(args.mode, args.working_directory, args.model)
            if args.chat_id not in self.loaded:
                await self.call_async("thread/resume", {"threadId": args.chat_id, **options})
                self.loaded.add(args.chat_id)
            inputs = [{"type": "text", "text": prompt}]
            inputs.extend({"type": "localImage", "path": str(path)} for path in args.images)
            sandbox = {"read-only": "readOnly",
                       "danger-full-access": "dangerFullAccess"}[options.pop("sandbox")]
            submitted = True
            await self.call_async("turn/start", {
                "threadId": args.chat_id, "input": inputs, **options,
                "sandboxPolicy": {"type": sandbox},
            })
            with self.lock:
                self.pending_threads.discard(args.chat_id)
            deadline = time.monotonic() + self.human_job_timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise LocalizedTimeoutError("provider.codex.error.turnTimeout")
                try:
                    event = await asyncio.wait_for(events.get(), remaining)
                except TimeoutError:
                    raise LocalizedTimeoutError("provider.codex.error.turnTimeout") from None
                if event["method"] == "bureau/error":
                    if isinstance(event["params"].get("failure"), LocalizedError):
                        raise event["params"]["failure"]
                    raise RuntimeError(event["params"]["message"])
                if event["method"] == "turn/completed":
                    finished = True
                yield event
                if finished:
                    return
        finally:
            if submitted and not finished:
                with self.lock:
                    self.blocked_sessions.add(args.chat_id)
                    turn_id = self.turns.get(args.chat_id)
                if turn_id:
                    try:
                        await self.call_async(
                            "turn/interrupt", {"threadId": args.chat_id, "turnId": turn_id},
                            timeout=self.abort_confirmation_timeout,
                        )
                    except (OSError, RuntimeError, TimeoutError):
                        self.logger.exception("Interruzione Codex non confermata")
            with self.lock:
                self.events.pop(args.chat_id, None)
                self.turns.pop(args.chat_id, None)

    def stream(self, args, prompt):
        self.start()
        iterator = self.stream_events(args, prompt)
        try:
            while True:
                try:
                    yield self.host.run(iterator.__anext__, timeout=None)
                except StopAsyncIteration:
                    return
        finally:
            self.host.run(iterator.aclose, timeout=30)
