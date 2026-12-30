"""Management of the Codex app-server process and JSON-RPC protocol."""

import asyncio
import json
import os
import time

from bureau.core.service_result import LocalizedError, LocalizedRuntimeError, LocalizedTimeoutError
from providers.jsonrpc import JsonRpcManager
from .config import INTERACTIVE_CONFIG
from .interactions import COMMAND, FILE_CHANGE, PERMISSIONS, USER_INPUT, CodexInteractionTurn, unsupported


class CodexManager(JsonRpcManager):
    """Connessione JSON-RPC locale; nessun prompt viene ritentato."""

    def __init__(self, *, command, home, available, thread_options, logger,
                 abort_confirmation_timeout, human_job_timeout, host, generated_images,
                 run_db, notify, publish, human_request_timeout, interaction_text_limit):
        super().__init__(logger=logger, provider_name="Codex", host=host)
        self.command = command
        self.home = home
        self.generated_images = generated_images
        self.available = available
        self.thread_options = thread_options
        self.abort_confirmation_timeout = abort_confirmation_timeout
        self.human_job_timeout = human_job_timeout
        self.context_usage = {}
        self.run_db = run_db
        self.notify = notify
        self.publish = publish
        self.human_request_timeout = human_request_timeout
        self.interaction_text_limit = interaction_text_limit
        self.interaction_turns = {}
        self.chat_interactions = {}
        self.interrupting = set()

    @property
    def loop(self):
        return self.host.loop

    def run(self, operation, timeout=60):
        return self.host.run(operation, timeout=timeout)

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
                params = message.get("params")
                if not isinstance(params, dict):
                    params = {}
                thread_id = params.get("threadId")
                if not isinstance(thread_id, str):
                    thread_id = None
                with self.lock:
                    target = self.events.get(thread_id)
                    turn = self.chat_interactions.get(thread_id)
                    if target and "id" not in message:
                        if message["method"] == "turn/started":
                            self.turns[thread_id] = params["turn"]["id"]
                        elif message["method"] == "turn/completed":
                            self.turns.pop(thread_id, None)
                if "id" in message:
                    if (turn and message["method"] in (USER_INPUT, COMMAND, FILE_CHANGE, PERMISSIONS)
                            and params.get("turnId") and turn.active(params)
                            and isinstance(params.get("itemId"), str) and params["itemId"]
                            and turn.start(message)):
                        continue
                    detail = f"Richiesta interattiva Codex non supportata: {message['method']}"
                    failure = unsupported(message["method"])
                    if turn:
                        turn.fail(failure)
                    await self.send_async({"id": message["id"], "error": {"code": -32601, "message": detail}})
                    if target:
                        target.put_nowait({"method": "bureau/error", "params": {"failure": failure}})
                    else:
                        self.logger.error(detail)
                elif target:
                    if turn:
                        turn.observe(message["method"], params)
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
        result = self.call("thread/start", {**self.thread_options("agent", cwd), "config": INTERACTIVE_CONFIG})
        thread_id = result["thread"]["id"]
        with self.lock:
            self.loaded.add(thread_id)
            self.pending_threads.add(thread_id)
        return thread_id

    def interrupt(self, chat_id):
        with self.lock:
            turn_id = self.turns.get(chat_id)
            if turn_id:
                self.interrupting.add(chat_id)
                interaction = self.chat_interactions.get(chat_id)
                if interaction:
                    interaction.closed = True
        if not turn_id:
            raise LocalizedRuntimeError("provider.codex.error.abortNotReady")
        self.call("turn/interrupt", {"threadId": chat_id, "turnId": turn_id},
                  timeout=self.abort_confirmation_timeout)

    def steering_target(self, job_id):
        with self.lock:
            turn = self.interaction_turns.get(job_id)
            if not turn or turn.pending or self.closing:
                return None
            turn_id = self.turns.get(turn.chat_id)
            if turn_id and turn.active({"turnId": turn_id}):
                return turn.chat_id, turn_id
        return None

    async def steer_turn(self, job_id, request_id, content):
        target = self.steering_target(job_id)
        if not target:
            raise LocalizedRuntimeError("api.job.sdkNoLongerActive")
        thread_id, turn_id = target
        result = await self.call_async("turn/steer", {
            "threadId": thread_id, "expectedTurnId": turn_id,
            "clientUserMessageId": request_id,
            "input": [{"type": "text", "text": content}],
        })
        if not isinstance(result, dict) or result.get("turnId") != turn_id:
            raise LocalizedRuntimeError("api.job.outcomeUncertainNoRetry")
        return request_id

    async def stream_events(self, args, prompt, job_id=None):
        events = asyncio.Queue()
        interaction = CodexInteractionTurn(self, args, job_id, events) if job_id else None
        with self.lock:
            if args.chat_id in self.blocked_sessions:
                raise LocalizedRuntimeError("provider.codex.error.uncertain")
            if args.chat_id in self.events:
                raise LocalizedRuntimeError("provider.codex.error.sessionBusy")
            self.events[args.chat_id] = events
            if job_id:
                self.interaction_turns[job_id] = self.chat_interactions[args.chat_id] = interaction
        submitted = False
        finished = False
        try:
            options = self.thread_options(args.mode, args.working_directory, args.model)
            if args.chat_id not in self.loaded:
                await self.call_async("thread/resume", {
                    "threadId": args.chat_id, **options,
                    **({"config": INTERACTIVE_CONFIG} if job_id else {}),
                })
                self.loaded.add(args.chat_id)
            inputs = [{"type": "text", "text": prompt}]
            inputs.extend({"type": "localImage", "path": str(path)} for path in args.images)
            sandbox = {"read-only": "readOnly",
                       "danger-full-access": "dangerFullAccess"}[options.pop("sandbox")]
            submitted = True
            await self.call_async("turn/start", {
                "threadId": args.chat_id, "input": inputs, **options,
                **({"effort": args.reasoning_effort} if args.reasoning_effort else {}),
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
            if interaction:
                interaction.closed = True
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
                self.interrupting.discard(args.chat_id)
                if job_id:
                    self.interaction_turns.pop(job_id, None)
                    self.chat_interactions.pop(args.chat_id, None)
            if interaction:
                await interaction.close()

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
