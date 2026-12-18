"""Prova opt-in della convivenza reale degli SDK Copilot e Claude."""

import argparse
import asyncio
import importlib.metadata
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path


class LoopProbe:
    def __init__(self, threshold):
        self.threshold = threshold
        self.interval = min(0.05, threshold / 5)
        self.loop = asyncio.get_running_loop()
        self.gaps = []
        self.ticks = []
        self.previous = None
        self.handle = None

    def _tick(self):
        now = time.monotonic()
        if self.previous is not None:
            self.gaps.append(now - self.previous)
        self.previous = now
        self.ticks.append(now)
        self.handle = self.loop.call_later(self.interval, self._tick)

    def start(self):
        self.gaps.clear()
        self.ticks.clear()
        self.previous = None
        self._tick()

    def stop(self):
        if self.handle is not None:
            self.handle.cancel()
            self.handle = None
        return {
            "ticks": len(self.ticks),
            "max_tick_ms": round(max(self.gaps, default=0) * 1000, 1),
            "over_limit": any(gap > self.threshold for gap in self.gaps),
        }

    async def measure(self, name, operation, *, expect_over_limit=False):
        self.start()
        started = time.monotonic()
        try:
            result = await asyncio.wait_for(operation(), timeout=240)
        except BaseException:
            metrics = self.stop()
            metrics["duration_s"] = round(time.monotonic() - started, 2)
            print(f"{name}: failure metrics={metrics}", flush=True)
            raise
        metrics = self.stop()
        metrics["duration_s"] = round(time.monotonic() - started, 2)
        print(f"{name}: {metrics}", flush=True)
        if metrics["over_limit"] != expect_over_limit:
            raise RuntimeError(f"intervallo loop oltre soglia in {name}")
        return result, metrics


class CopilotProbe:
    def __init__(self, profile, cli_path, workspace, loop, activity):
        self.profile = profile
        self.cli_path = cli_path
        self.workspace = workspace
        self.loop = loop
        self.activity = activity
        self.client = None
        self.session = None
        self.session_id = str(uuid.uuid4())
        self.unsubscribe = None

    async def start(self):
        from copilot import CopilotClient, RuntimeConnection

        self.client = CopilotClient(
            mode="coding-agent",
            runtime=RuntimeConnection.for_spawned_stdio(
                path=self.cli_path, base_directory=str(self.workspace),
            ),
        )
        await self.client.start()
        self.session = await self.client.create_session(
            model="auto",
            session_id=self.session_id,
            working_directory=str(self.workspace),
            config_directory=str(self.profile / ".copilot"),
            enable_config_discovery=False,
            events={"streaming": True},
            tools={"available_tools": []},
        )

        def on_event(event):
            event_type = getattr(getattr(event, "type", None), "value", None)
            if event_type == "assistant.message_delta":
                self.loop.call_soon_threadsafe(self.activity.mark_stream, time.monotonic())

        self.unsubscribe = self.session.on(on_event)

    async def turn(self, prompt):
        self.activity.start = time.monotonic()
        result = await self.session.send_and_wait(prompt, timeout=180)
        self.activity.finish = time.monotonic()
        event_type = getattr(getattr(result, "type", None), "value", None)
        content = getattr(getattr(result, "data", None), "content", None)
        if (
            event_type != "assistant.message"
            or not isinstance(content, str)
            or "CONVIVENZA" not in content
        ):
            raise RuntimeError("Copilot non ha concluso il turno con un messaggio")

    async def close(self):
        if self.unsubscribe is not None:
            self.unsubscribe()
            self.unsubscribe = None
        try:
            if self.session is not None:
                try:
                    await self.session.disconnect()
                finally:
                    self.session = None
                    await self.client.delete_session(self.session_id)
        finally:
            if self.client is not None:
                await self.client.stop()
                self.client = None


class ClaudeProbe:
    def __init__(self, cli_path, workspace, loop, activity):
        self.cli_path = cli_path
        self.workspace = workspace
        self.loop = loop
        self.activity = activity
        self.client = None
        self.session_id = str(uuid.uuid4())
        self.connected = False

    async def start(self):
        from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient

        options = ClaudeAgentOptions(
            cli_path=self.cli_path,
            cwd=str(self.workspace),
            session_id=self.session_id,
            setting_sources=[],
            tools=[],
            allowed_tools=[],
            permission_mode="dontAsk",
            max_turns=1,
            max_budget_usd=0.25,
            include_partial_messages=True,
        )
        self.client = ClaudeSDKClient(options)
        await self.client.connect()
        self.connected = True

    async def turn(self, prompt):
        from claude_agent_sdk.types import ResultMessage, StreamEvent

        self.activity.start = time.monotonic()
        await self.client.query(prompt)
        result_seen = False
        expected_reply = False
        async for message in self.client.receive_response():
            if isinstance(message, StreamEvent):
                event_type = message.event.get("type")
                if event_type == "content_block_delta":
                    self.loop.call_soon_threadsafe(
                        self.activity.mark_stream, time.monotonic(),
                    )
            elif isinstance(message, ResultMessage):
                result_seen = True
                if message.is_error:
                    raise RuntimeError("Claude ha restituito un errore")
                expected_reply = "CONVIVENZA" in (message.result or "")
        self.activity.finish = time.monotonic()
        if not result_seen or not expected_reply:
            raise RuntimeError("Claude non ha concluso il turno")

    async def close(self):
        try:
            if self.client is not None:
                await self.client.disconnect()
                self.client = None
        finally:
            if self.connected:
                try:
                    from claude_agent_sdk import delete_session

                    await asyncio.to_thread(delete_session, self.session_id)
                finally:
                    self.connected = False


class Activity:
    def __init__(self):
        self.start = None
        self.first_stream = None
        self.finish = None

    def mark_stream(self, timestamp):
        if self.first_stream is None:
            self.first_stream = timestamp


def _event_interval(activity):
    if activity.start is None or activity.finish is None:
        raise RuntimeError("intervallo del turno SDK incompleto")
    return activity.start, activity.finish


def _version(command, environment):
    completed = subprocess.run(
        [command, "--version"], capture_output=True, text=True, timeout=15,
        check=False, env=environment, stdin=subprocess.DEVNULL,
    )
    if completed.returncode:
        raise RuntimeError(f"impossibile rilevare la versione di {Path(command).name}")
    version = (completed.stdout or completed.stderr).splitlines()
    match = re.search(r"\b\d+(?:\.\d+){1,3}(?:[-+][A-Za-z0-9.-]+)?\b",
                      version[0] if version else "")
    return match.group(0) if match else "versione non riconosciuta"


def _prepare_environment(profile):
    environment = os.environ.copy()
    for name in (
        "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN",
        "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_CONFIG_DIR", "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
        "COPILOT_GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN",
        "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN",
        "AWS_PROFILE", "GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_API_KEY",
    ):
        environment.pop(name, None)
    environment.update({
        "HOME": str(profile),
        "USERPROFILE": str(profile),
        "COPILOT_HOME": str(profile / ".copilot"),
        "LOCALAPPDATA": str(profile / "AppData" / "Local"),
        "APPDATA": str(profile / "AppData" / "Roaming"),
        "CI": "1",
    })
    os.environ.clear()
    os.environ.update(environment)
    for name in ("COPILOT_HOME", "LOCALAPPDATA", "APPDATA"):
        Path(environment[name]).mkdir(parents=True, exist_ok=True)
    return environment


async def _calibrate(seconds):
    probe = LoopProbe(float("inf"))
    _, metrics = await probe.measure(
        "calibrazione loop inattivo",
        lambda: asyncio.sleep(seconds),
    )
    baseline = metrics["max_tick_ms"]
    recommended = min(30000, max(500, round(baseline * 10)))
    detector = LoopProbe(recommended / 1000)

    async def deliberate_block():
        await asyncio.sleep(detector.interval * 2)
        time.sleep(detector.threshold * 1.25)
        await asyncio.sleep(detector.interval * 2)

    _, detector_test = await detector.measure(
        "autoverifica blocco sincrono indotto",
        deliberate_block,
        expect_over_limit=True,
    )
    print(
        f"baseline_max_tick_ms={baseline}; "
        f"soglia_iniziale_consigliata_ms={recommended}; "
        f"blocco_indotto_rilevato={detector_test['over_limit']}; "
        "registrare e calibrare il valore per questo host",
        flush=True,
    )


async def _run_probe(args):
    profile = Path(os.environ["BUREAU_TEST_SHARED_LOOP_HOME"]).expanduser().resolve()
    if (
        not profile.is_dir()
        or profile == Path.home().resolve()
        or not (profile / ".bureau-test-profile").is_file()
    ):
        raise RuntimeError("profilo opt-in assente o privo del marcatore di prova")

    environment = _prepare_environment(profile)
    copilot_path = shutil.which(os.environ["BUREAU_TEST_COPILOT_BIN"])
    claude_path = shutil.which(os.environ["BUREAU_TEST_CLAUDE_BIN"])
    if not copilot_path or not claude_path:
        raise RuntimeError("percorso CLI Copilot o Claude non disponibile")

    loop = asyncio.get_running_loop()

    print(
        "runtime: "
        f"python={sys.version.split()[0]} "
        f"loop_id={id(loop)} thread_id={threading.get_ident()} "
        f"thread={threading.current_thread().name}",
        flush=True,
    )
    print(
        "versioni: "
        f"microsoft-copilot-sdk={importlib.metadata.version('microsoft-copilot-sdk')} "
        f"copilot-cli={_version(copilot_path, environment)} "
        f"claude-agent-sdk={importlib.metadata.version('claude-agent-sdk')} "
        f"claude-cli={_version(claude_path, environment)}",
        flush=True,
    )

    threshold = args.threshold_ms / 1000
    probe = LoopProbe(threshold)

    async def deliberate_block():
        await asyncio.sleep(probe.interval * 2)
        time.sleep(threshold * 1.25)
        await asyncio.sleep(probe.interval * 2)

    _, detector_test = await probe.measure(
        "autoverifica blocco sincrono indotto",
        deliberate_block,
        expect_over_limit=True,
    )
    if not detector_test["over_limit"]:
        raise RuntimeError("il rilevatore non ha rilevato il blocco sincrono")

    with tempfile.TemporaryDirectory(prefix="bureau-sdk-shared-") as workdir:
        workspaces = [
            Path(workdir) / "copilot",
            Path(workdir) / "claude",
        ]
        for workspace in workspaces:
            workspace.mkdir()

        copilot_activity, claude_activity = Activity(), Activity()
        copilot = CopilotProbe(
            profile, copilot_path, workspaces[0], loop, copilot_activity,
        )
        claude = ClaudeProbe(claude_path, workspaces[1], loop, claude_activity)
        prompt = (
            "Rispondi esclusivamente con la parola CONVIVENZA. "
            "Non usare strumenti, non leggere né modificare file."
        )

        async def close_both():
            outcomes = await asyncio.gather(
                copilot.close(), claude.close(), return_exceptions=True,
            )
            failures = [item for item in outcomes if isinstance(item, BaseException)]
            if failures:
                raise RuntimeError("chiusura di uno o più SDK non riuscita") from failures[0]

        try:
            await probe.measure(
                "insieme: avvio sovrapposto",
                lambda: asyncio.gather(copilot.start(), claude.start()),
            )

            async def solo_turn(sdk):
                await sdk.turn(prompt)
                await asyncio.sleep(0)

            for name, sdk in (("Copilot", copilot), ("Claude", claude)):
                await probe.measure(
                    f"{name} solo: turno",
                    lambda sdk=sdk: solo_turn(sdk),
                )
                if sdk.activity.first_stream is None:
                    raise RuntimeError(f"{name} non ha prodotto streaming nel turno isolato")
                print(
                    f"{name} solo: "
                    f"first_delta_ms={round((sdk.activity.first_stream - sdk.activity.start) * 1000, 1)} "
                    f"duration_s={round(sdk.activity.finish - sdk.activity.start, 2)}",
                    flush=True,
                )

            copilot_activity, claude_activity = Activity(), Activity()
            copilot.activity = copilot_activity
            claude.activity = claude_activity

            async def concurrent_turns():
                ready = asyncio.Event()
                count = 0

                async def run_turn(sdk):
                    nonlocal count
                    count += 1
                    if count == 2:
                        ready.set()
                    await ready.wait()
                    await sdk.turn(prompt)

                await asyncio.gather(
                    run_turn(copilot),
                    run_turn(claude),
                )
                await asyncio.sleep(0)

            _, turn_metrics = await probe.measure(
                "insieme: turni in streaming",
                concurrent_turns,
            )
            for name, activity in (
                ("Copilot", copilot_activity),
                ("Claude", claude_activity),
            ):
                if activity.first_stream is None:
                    raise RuntimeError(f"{name} non ha prodotto eventi di streaming")
                _event_interval(activity)
                print(
                    f"{name} stream: "
                    f"first_delta_ms={round((activity.first_stream - activity.start) * 1000, 1)} "
                    f"duration_s={round(activity.finish - activity.start, 2)}",
                    flush=True,
                )

            copilot_start, copilot_end = _event_interval(copilot_activity)
            claude_start, claude_end = _event_interval(claude_activity)
            overlap_start = max(copilot_start, claude_start)
            overlap_end = min(copilot_end, claude_end)
            if overlap_end <= overlap_start:
                raise RuntimeError("i turni dei due SDK non si sono sovrapposti")
            if not all(
                overlap_start <= activity.first_stream <= overlap_end
                for activity in (copilot_activity, claude_activity)
            ):
                raise RuntimeError("gli SDK non hanno entrambi avanzato durante la sovrapposizione")
            ticks_during_turns = sum(
                overlap_start <= tick <= overlap_end for tick in probe.ticks
            )
            if ticks_during_turns < 2:
                raise RuntimeError("callback indipendente insufficiente durante i turni")
            print(
                "sovrapposizione: "
                f"duration_s={round(overlap_end - overlap_start, 2)} "
                f"callback_indipendenti={ticks_during_turns} "
                f"max_tick_ms={turn_metrics['max_tick_ms']} "
                f"soglia_ms={args.threshold_ms}",
                flush=True,
            )
        finally:
            await probe.measure(
                "insieme: chiusura sovrapposta",
                close_both,
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--calibration-seconds", type=float, default=10)
    parser.add_argument("--threshold-ms", type=int)
    args = parser.parse_args()
    if args.calibrate:
        if not 1 <= args.calibration_seconds <= 120:
            parser.error("--calibration-seconds deve essere tra 1 e 120")
        _run_loop(_calibrate(args.calibration_seconds))
        return 0
    if os.environ.get("BUREAU_TEST_SHARED_SDK") != "1":
        parser.error("impostare BUREAU_TEST_SHARED_SDK=1 per la prova reale")
    if args.threshold_ms is None or not 100 <= args.threshold_ms <= 30000:
        parser.error("--threshold-ms è obbligatorio (100–30000)")
    for name in (
        "BUREAU_TEST_SHARED_LOOP_HOME",
        "BUREAU_TEST_COPILOT_BIN",
        "BUREAU_TEST_CLAUDE_BIN",
    ):
        if not os.environ.get(name):
            parser.error(f"impostare {name}")
    try:
        _run_loop(_run_probe(args))
    except Exception as exc:
        print(
            f"prova non superata: fase o SDK in errore ({type(exc).__name__})",
            file=sys.stderr,
        )
        return 1
    print("prova superata: stessa loop identity, streaming concorrente e chiusura", flush=True)
    return 0


def _run_loop(coroutine):
    loop = (
        asyncio.ProactorEventLoop()
        if sys.platform == "win32"
        else asyncio.new_event_loop()
    )
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coroutine)
    finally:
        loop.close()
        asyncio.set_event_loop(None)


if __name__ == "__main__":
    raise SystemExit(main())
