"""Management of the Antigravity process and the ACP protocol."""

import asyncio
import base64
import json
import mimetypes
import queue
import time
import uuid

from bureau.core.service_result import LocalizedError, LocalizedRuntimeError, LocalizedTimeoutError
from bureau.core.image_commands import image_command_display
from providers.jsonrpc import JsonRpcManager
from .images import AcpImages


class AntigravityManager(JsonRpcManager):
    """Connessione ACP e decisioni interattive dei lavori Antigravity."""

    def __init__(self, *, command, available, valid_session, attach_usage,
                 human_timeout, logger, host, directory, generated_images):
        super().__init__(logger=logger, provider_name="Antigravity", host=host)
        self.command = command
        self.directory = directory
        self.generated_images = generated_images
        self.available = available
        self.valid_session = valid_session
        self.attach_usage = attach_usage
        self.human_timeout = human_timeout
        self.models = {}

    def close(self):
        super().close()
        with self.lock:
            self.models.clear()

    def initialize(self):
        with self.lock:
            if self.failure:
                raise self.failure
            if self.closing:
                raise LocalizedRuntimeError("provider.antigravity.error.closing")
            if self.process is not None:
                if self.process.returncode is not None:
                    raise LocalizedRuntimeError("provider.antigravity.error.terminated")
                return
            if not self.available():
                raise LocalizedRuntimeError("provider.antigravity.error.cliMissing")
        self.host.run(lambda: self.spawn([self.command(), "acp"]), timeout=30)
        try:
            result = self.call("initialize", {
                "protocolVersion": 1, "clientCapabilities": {},
                "clientInfo": {"name": "bureau", "version": "1.0"},
            }, start=False)
            if result.get("protocolVersion") != 1 or not result.get("agentCapabilities", {}).get("loadSession"):
                raise LocalizedRuntimeError("provider.antigravity.error.incompatibleAcp")
        except (OSError, RuntimeError, TimeoutError):
            self.close()
            raise

    async def send_async(self, message):
        await super().send_async({"jsonrpc": "2.0", **message})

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
                    target = self.events.get(params.get("sessionId"))
                if target:
                    target.put_nowait(message)
                elif "id" in message:
                    await self.send_async({"id": message["id"], "error": {
                        "code": -32601, "message": "Richiesta ACP non disponibile",
                    }})
        except (OSError, ValueError, RuntimeError):
            self.logger.exception("Connessione Antigravity interrotta")
        finally:
            with self.lock:
                self.failure = LocalizedRuntimeError("provider.antigravity.error.connectionLost")
                for target in self.pending.values():
                    if isinstance(target, asyncio.Future):
                        self.deliver_response(target, {"_bureau_failure": self.failure})
                for target in self.events.values():
                    target.put_nowait({"method": "bureau/error", "params": {"failure": self.failure}})

    def new_session(self, cwd):
        result = self.call("session/new", {"cwd": cwd, "mcpServers": []})
        chat_id = result.get("sessionId")
        if not self.valid_session(chat_id):
            raise LocalizedRuntimeError("provider.antigravity.error.invalidSessionId")
        models = result.get("models")
        current_model = models.get("currentModelId") if isinstance(models, dict) else None
        with self.lock:
            self.loaded.add(chat_id)
            self.pending_threads.add(chat_id)
            if isinstance(current_model, str) and current_model:
                self.models[chat_id] = current_model
        return result

    def sessions(self):
        cursor = None
        seen = set()
        while True:
            result = self.call("session/list", {"cursor": cursor})
            sessions = result.get("sessions")
            if not isinstance(sessions, list):
                raise LocalizedRuntimeError("provider.antigravity.error.invalidSessionList")
            yield from sessions
            cursor = result.get("nextCursor")
            if not cursor:
                return
            if cursor in seen:
                raise LocalizedRuntimeError("provider.antigravity.error.cyclicPagination")
            seen.add(cursor)

    def independent_reader(self):
        return AntigravityManager(
            command=self.command, available=self.available, directory=self.directory,
            generated_images=self.generated_images, valid_session=self.valid_session,
            attach_usage=self.attach_usage, human_timeout=self.human_timeout,
            logger=self.logger, host=self.host,
        )

    def history(self, chat_id, cwd):
        if chat_id in self.pending_threads:
            return []
        # Un processo distinto evita di interferire con un turno attivo.
        reader = self.independent_reader()
        events = queue.Queue()
        try:
            reader.start()
            with reader.lock:
                reader.events[chat_id] = events
            reader.call("session/load", {"sessionId": chat_id, "cwd": cwd, "mcpServers": []})
            messages = []
            images = AcpImages(self, chat_id)
            while not events.empty():
                event = events.get_nowait()
                update = (event.get("params") or {}).get("update") or {}
                messages.extend(images.observe(update))
                kind = update.get("sessionUpdate")
                content = update.get("content") or {}
                if kind not in {"user_message_chunk", "agent_message_chunk", "agent_thought_chunk"}:
                    continue
                if content.get("type") != "text" or not isinstance(content.get("text"), str):
                    continue
                role = {"user_message_chunk": "user", "agent_message_chunk": "bot",
                        "agent_thought_chunk": "thought"}[kind]
                message_id = update.get("messageId")
                if messages and messages[-1]["role"] == role and (
                        not message_id or messages[-1].get("event_id") == message_id):
                    messages[-1]["content"] += content["text"]
                else:
                    messages.append({"role": role, "content": content["text"], "ts": None,
                                     "event_id": message_id, "model": None})
            for message in messages:
                if message["role"] == "user":
                    message["content"] = image_command_display(message["content"])
            self.attach_usage(chat_id, messages)
            return messages
        finally:
            reader.close()

    async def stream_events(self, args, prompt, job_id):
        events = asyncio.Queue()
        request_id = str(uuid.uuid4())
        with self.lock:
            if args.chat_id in self.blocked_sessions:
                raise LocalizedRuntimeError("provider.antigravity.error.uncertain")
            if args.chat_id in self.events:
                raise LocalizedRuntimeError("provider.antigravity.error.sessionBusy")
            self.events[args.chat_id] = events
        submitted = False
        finished = False
        try:
            if args.chat_id not in self.loaded:
                resumed = await self.call_async("session/resume", {
                    "sessionId": args.chat_id, "cwd": args.working_directory, "mcpServers": [],
                })
                models = resumed.get("models") if isinstance(resumed, dict) else None
                current_model = models.get("currentModelId") if isinstance(models, dict) else None
                with self.lock:
                    self.loaded.add(args.chat_id)
                    if isinstance(current_model, str) and current_model:
                        self.models[args.chat_id] = current_model
            await self.call_async("session/set_mode", {"sessionId": args.chat_id, "modeId": "default"})
            if args.model != "auto":
                await self.call_async("session/set_model", {"sessionId": args.chat_id, "modelId": args.model})
                with self.lock:
                    self.models[args.chat_id] = args.model
            inputs = [{"type": "text", "text": prompt}]
            for image in args.images:
                content = await asyncio.to_thread(image.read_bytes)
                inputs.append({"type": "image", "data": base64.b64encode(content).decode("ascii"),
                               "mimeType": mimetypes.guess_type(str(image))[0]})
            with self.lock:
                self.pending[request_id] = events
                submitted = True
                self.turns[args.chat_id] = request_id
                self.pending_threads.discard(args.chat_id)
            await self.send_async({"id": request_id, "method": "session/prompt", "params": {
                "sessionId": args.chat_id, "prompt": inputs,
            }})
            deadline = time.monotonic() + self.human_timeout()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise LocalizedTimeoutError("provider.antigravity.error.turnTimeout")
                try:
                    event = await asyncio.wait_for(events.get(), remaining)
                except TimeoutError:
                    raise LocalizedTimeoutError("provider.antigravity.error.turnTimeout") from None
                if event.get("method") == "bureau/error":
                    if isinstance(event["params"].get("failure"), LocalizedError):
                        raise event["params"]["failure"]
                    raise RuntimeError(event["params"]["message"])
                if event.get("id") == request_id and "method" not in event:
                    finished = True
                    if "error" in event:
                        detail = event["error"].get("message")
                        if detail:
                            raise RuntimeError(detail)
                        raise LocalizedRuntimeError("provider.antigravity.error.turnFailed")
                    yield {"method": "bureau/result", "params": event["result"]}
                    return
                yield event
        finally:
            with self.lock:
                interrupt = submitted and not finished and args.chat_id not in self.blocked_sessions
                if interrupt:
                    self.blocked_sessions.add(args.chat_id)
            if interrupt:
                try:
                    await self.interrupt_async(args.chat_id)
                except (OSError, RuntimeError):
                    self.logger.exception("Interruzione Antigravity non confermata")
            with self.lock:
                self.events.pop(args.chat_id, None)
                self.pending.pop(request_id, None)
                self.turns.pop(args.chat_id, None)

    async def interrupt_async(self, chat_id):
        with self.lock:
            if chat_id not in self.turns:
                raise LocalizedRuntimeError("provider.antigravity.error.turnNotReady")
        await self.send_async({"method": "session/cancel", "params": {"sessionId": chat_id}})

    def interrupt(self, chat_id):
        return self.host.run(lambda: self.interrupt_async(chat_id), timeout=30)

    def stream(self, args, prompt, job_id):
        self.start()
        iterator = self.stream_events(args, prompt, job_id)
        try:
            while True:
                try:
                    yield self.host.run(iterator.__anext__, timeout=None)
                except StopAsyncIteration:
                    return
        finally:
            self.host.run(iterator.aclose, timeout=30)
