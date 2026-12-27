import isolated_env
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from bureau.core.config import Config
from bureau.core.service_result import localized_message


EXTERNAL_ID = "00000000-0000-4000-8000-000000000001"


def fake_server():
    def send(message):
        print(json.dumps(message), flush=True)

    def notify(method, params):
        send({"method": method, "params": params})

    def thread(thread_id):
        return {
            "id": thread_id, "name": None, "preview": "Chat esterna",
            "createdAt": 1700000000, "updatedAt": 1700000010,
            "cwd": os.getcwd(), "model": "codex-test", "status": {"type": "idle"},
        }

    threads = {EXTERNAL_ID: thread(EXTERNAL_ID)}
    turns = {EXTERNAL_ID: [{
        "id": "external-turn", "status": "completed", "startedAt": 1700000000,
        "completedAt": 1700000010, "items": [
            {"id": "u1", "type": "userMessage", "content": [{"type": "text", "text": "Ciao"}]},
            {"id": "a1", "type": "agentMessage", "text": "Salve"},
        ],
    }]}
    requests = []
    reversed_requests = []
    for line in sys.stdin:
        message = json.loads(line)
        if "method" not in message:
            continue
        method, params = message["method"], message.get("params", {})
        requests.append(message)
        result = {}
        if method == "initialized":
            continue
        if method == "account/read":
            result = {"account": {"type": "chatgpt", "email": "non-esporre@example.test"}}
        elif method == "account/usage/read":
            result = {"summary": {"lifetimeTokens": 1200, "peakDailyTokens": 300,
                                  "currentStreakDays": 2, "longestStreakDays": 4},
                      "dailyUsageBuckets": [{"startDate": "2026-11-12", "tokens": 300}]}
        elif method == "model/list":
            result = {"data": [{"model": "codex-test", "hidden": False}], "nextCursor": None}
        elif method == "thread/start":
            thread_id = str(uuid.uuid4())
            threads[thread_id] = {**thread(thread_id), "cwd": params["cwd"]}
            result = {"thread": threads[thread_id]}
        elif method in {"thread/read", "thread/resume"}:
            result = {"thread": threads[params["threadId"]]}
        elif method == "thread/list":
            result = {"data": [t for tid, t in threads.items() if tid in turns]}
        elif method == "thread/turns/list":
            result = {"data": turns.get(params["threadId"], [])}
        elif method == "thread/name/set":
            threads[params["threadId"]]["name"] = params["name"]
        elif method == "thread/delete":
            threads.pop(params["threadId"])
            turns.pop(params["threadId"], None)
        elif method == "turn/start":
            thread_id = params["threadId"]
            text = params["input"][0]["text"]
            turn = {
                "id": str(uuid.uuid4()), "status": "inProgress", "items": [],
                "startedAt": 1700000000, "completedAt": 1700000010,
            }
            turns.setdefault(thread_id, []).append(turn)
            send({"id": message["id"], "result": {"turn": turn}})
            if text == "not-started":
                continue
            notify("turn/started", {"threadId": thread_id, "turn": turn})
            if text == "interaction":
                send({"id": "interactive", "method": "item/tool/requestUserInput",
                      "params": {"threadId": thread_id}})
                continue
            notify("item/started", {"threadId": thread_id, "item": {
                "type": "commandExecution", "id": "cmd", "command": "echo ciao",
            }})
            notify("item/reasoning/summaryTextDelta", {
                "threadId": thread_id, "itemId": "thought", "delta": "Penso",
            })
            notify("item/agentMessage/delta", {"threadId": thread_id, "delta": "Fatto"})
            if text == "wait":
                continue
            turn["status"] = "failed" if text == "fail" else "completed"
            if text == "fail":
                turn["error"] = {"message": "Credito esaurito"}
            item = {"type": "agentMessage", "id": "answer", "text": "Fatto"}
            turn["items"] = [
                {"type": "userMessage", "id": "user", "content": params["input"]}, item,
            ]
            if text.startswith("/image") and "native image generation tool" in text and "quale auto" in text:
                generation = {"type": "imageGeneration", "id": "img", "status": "completed",
                              "result": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8uoAAAAASUVORK5CYII=",
                              "revisedPrompt": "Cat"}
                turn["items"].insert(1, generation)
                notify("item/completed", {"threadId": thread_id, "item": generation})
            notify("item/completed", {"threadId": thread_id, "item": item})
            notify("turn/completed", {"threadId": thread_id, "turn": turn})
            continue
        elif method == "turn/interrupt":
            turn = turns[params["threadId"]][-1]
            turn["status"] = "interrupted"
            notify("turn/completed", {"threadId": params["threadId"], "turn": turn})
        elif method == "test/requests":
            result = requests[:-1]
        elif method == "test/activate":
            notify("turn/started", {
                "threadId": params["threadId"], "turn": turns[params["threadId"]][-1],
            })
        elif method == "test/no-response":
            continue
        elif method == "test/reverse":
            reversed_requests.append(message)
            if len(reversed_requests) == 2:
                for pending in reversed(reversed_requests):
                    send({"id": pending["id"], "result": pending["params"]["value"]})
                reversed_requests.clear()
            continue
        elif method == "test/large":
            result = {"data": "x" * 300000}
        elif method == "test/invalid-stderr":
            sys.stderr.buffer.write(b"\xff\n" + b"x" * 100000 + b"\n")
            sys.stderr.buffer.flush()
            result = {"ok": True}
        elif method == "test/exit":
            return
        send({"id": message["id"], "result": result})


class CodexProviderTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.b = isolated_env.create_test_backend(self, home=self.home.name)
        runtimes = self.b.COMPONENTS["bureau.providers"].runtimes
        runtimes["codex"] = self.b.codex_manager
        real_create_process = asyncio.create_subprocess_exec
        project_root = str(Path(__file__).resolve().parents[1])

        async def fake_process(*_command, **kwargs):
            inherited_environment = kwargs.pop("env", os.environ)
            environment = {
                **inherited_environment,
                "PYTHONPATH": os.pathsep.join(filter(None, (
                    project_root, inherited_environment.get("PYTHONPATH", ""),
                ))),
            }
            return await real_create_process(
                sys.executable, str(Path(__file__).resolve()), "--fake-server",
                env=environment, **kwargs,
            )

        patches = [
            patch.object(self.b, "codex_available", return_value=True),
            patch.object(self.b, "native_sessions", return_value=[]),
            patch.object(
                self.b.PROVIDER_REGISTRY.adapter("antigravity").manager,
                "sessions", return_value=[],
            ),
            patch.object(self.b, "claude_status", return_value=(None, "Non installato")),
            patch.object(asyncio, "create_subprocess_exec", side_effect=fake_process),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.addCleanup(self.b.codex_manager.close)
        jobs = self.b.COMPONENTS["bureau.jobs"]

        def wait_jobs():
            with jobs.task_lock:
                futures = list(jobs.task_futures.values())
            for future in futures:
                future.result(timeout=10)

        self.addCleanup(wait_jobs)
        with self.b.DATABASE_SCOPE.open():
            db = self.b.get_db()
            for table in ("chat_jobs", "chats", "mcp_servers"):
                db.execute(f"DELETE FROM {table}")
            db.commit()
        self.client = isolated_env.test_client(self.b)
        isolated_env.login(self.client)

    def new_chat(self):
        response = self.client.post("/api/new-chat", json={"provider": "codex"})
        self.assertEqual(response.status_code, 200, response.json())
        return response.json()["chat_id"]

    def test_service_tasks_use_separate_ephemeral_read_only_threads(self):
        response = self.client.put("/api/autoname/settings", json={
            "task": "service", "provider": "codex",
        })
        self.assertEqual(response.status_code, 200)
        chat_id = self.new_chat()
        with patch.object(self.b.PROVIDER_REGISTRY.adapter("codex"), "history",
                          return_value=[{"role": "user", "content": "Hello"}]):
            response = self.client.post("/api/command", json={
                "command": "/autoname", "chat_id": chat_id,
            })
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["title"], "Fatto")
        with self.b.DATABASE_SCOPE.open():
            db = self.b.get_db()
            self.assertEqual(self.b.generate_git_commit_message("diff", db), "Fatto")
            with self.assertRaisesRegex(RuntimeError, "Credito esaurito"):
                self.b.generate_git_release_notes("fail", db)
        requests = self.b.codex_manager.call("test/requests", {})
        starts = [r["params"] for r in requests if r["method"] == "thread/start"]
        self.assertEqual(len(starts), 4)
        for start in starts[1:]:
            self.assertTrue(start["ephemeral"])
            self.assertEqual(start["sandbox"], "read-only")
        turns = [r["params"]["threadId"] for r in requests if r["method"] == "turn/start"]
        self.assertNotIn(chat_id, turns)
        self.assertEqual(len(set(turns)), 3)
        self.assertEqual(turns, [
            r["params"]["threadId"] for r in requests if r["method"] == "thread/unsubscribe"
        ])

    def test_codex_global_account_usage(self):
        response = self.client.get("/api/statistics/codex/account")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["summary"]["lifetimeTokens"], 1200)
        self.assertEqual(response.json()["dailyUsageBuckets"][0]["tokens"], 300)

    def send(self, chat_id, message="ciao", *, files=None, **extra):
        job_id = str(uuid.uuid4())
        response = self.client.post("/api/chat/stream", data={
            "chat_id": chat_id, "message": message, "mode": "agent",
            "permissions": '["all"]', "async": "true", "request_id": job_id, **extra,
        }, files=files)
        return job_id, response

    def wait(self, job_id, running=False):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            response = self.client.get(f"/api/chat/jobs/{job_id}")
            self.assertEqual(response.status_code, 200)
            job = response.json()
            if (job["progress"].get("content") if running else job["status"] != "running"):
                return job
            time.sleep(0.01)
        self.fail("Job Codex non terminato")

    def test_native_session_import_history_rename_delete(self):
        response = self.client.get("/api/chats")
        self.assertEqual(response.status_code, 200, response.json())
        chat = next(c for c in response.json() if c["id"] == EXTERNAL_ID)
        self.assertEqual(chat["provider"], "codex")
        history = self.client.get(f"/api/chats/{EXTERNAL_ID}")
        self.assertEqual([m["content"] for m in history.json()], ["Ciao", "Salve"])
        self.assertEqual(history.json()[0]["ts"], "2023-11-14T22:13:20+00:00")
        self.assertEqual(self.client.put(
            f"/api/chats/{EXTERNAL_ID}/title", json={"title": "Nuovo nome"},
        ).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/chats/{EXTERNAL_ID}").status_code, 200)
        self.assertEqual(self.client.get("/api/chats").json(), [])

    def test_new_chat_stream_progress_and_native_history(self):
        chat_id = self.new_chat()
        self.assertEqual(self.client.get(f"/api/chats/{chat_id}").json(), [])
        job_id, response = self.send(chat_id, mode="ask", permissions="[]")
        self.assertEqual(response.status_code, 202, response.json())
        job = self.wait(job_id)
        self.assertEqual((job["status"], job["runner"]), ("done", "codex"))
        self.assertEqual(job["result"]["reply"], "Fatto")
        self.assertEqual(job["result"]["provider"], "codex")
        self.assertEqual(job["progress"]["content"], "Fatto")
        self.assertEqual(job["progress"]["tools"][0]["data"]["toolName"], "commandExecution")
        self.assertEqual(job["progress"]["thoughts"][0]["content"], "Penso")
        self.assertEqual(len(self.client.get(f"/api/chats/{chat_id}").json()), 2)
        calls = self.b.codex_manager.call("test/requests", {})
        start = [c["params"] for c in calls if c["method"] == "turn/start"][-1]
        self.assertEqual(start["sandboxPolicy"], {"type": "readOnly"})
        self.assertEqual(start["approvalPolicy"], "never")
        job_id, response = self.send(chat_id, mode="agent", permissions='["all"]')
        self.assertEqual(response.status_code, 202, response.json())
        self.assertEqual(self.wait(job_id)["status"], "done")
        calls = self.b.codex_manager.call("test/requests", {})
        start = [c["params"] for c in calls if c["method"] == "turn/start"][-1]
        self.assertEqual(start["sandboxPolicy"], {"type": "dangerFullAccess"})

    def test_generated_image_job_and_history(self):
        chat_id = self.new_chat()
        command = "/image quale auto mi consigli di comprare?"
        job_id, response = self.send(chat_id, command)
        self.assertEqual(response.status_code, 202)
        image = self.wait(job_id)["progress"]["images"][0]
        self.assertEqual(image["generation"]["prompt"], "Cat")
        history = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertEqual(history[0]["content"], command)
        self.assertEqual(history[1]["image_url"], image["image_url"])
        self.assertEqual(self.client.get(image["image_url"]).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/chats/{chat_id}").status_code, 200)
        self.assertEqual(self.client.get(image["image_url"]).status_code, 404)

    def test_image_command_passes_detail_preferences_without_claiming_native_quality(self):
        chat_id = self.new_chat()
        for level, detail in (("low", "simple draft"), ("medium", "moderate detail"),
                              ("high", "fine detail")):
            command = f"/image {level} quale auto mi consigli?"
            job_id, response = self.send(chat_id, command)
            self.assertEqual(response.status_code, 202)
            job = self.wait(job_id)
            self.assertEqual(job["status"], "done")
            self.assertNotIn("quality", job["progress"]["images"][0]["generation"])
            calls = self.b.codex_manager.call("test/requests", {})
            turn = [c["params"] for c in calls if c["method"] == "turn/start"][-1]
            self.assertIn(detail, turn["input"][0]["text"])
            self.assertEqual(self.client.get(f"/api/chats/{chat_id}").json()[-3]["content"], command)

    def test_image_command_rejects_text_only(self):
        chat_id = self.new_chat()
        job_id, response = self.send(chat_id, "/image un gatto")
        self.assertEqual(response.status_code, 202)
        job = self.wait(job_id)
        self.assertEqual(job["status"], "error")
        self.assertIn("did not return a generated image", job["result"]["error"])

    def test_external_session_is_resumed_and_ask_is_read_only(self):
        self.client.get("/api/chats")
        job_id, response = self.send(EXTERNAL_ID, mode="ask", permissions="[]")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.wait(job_id)["status"], "done")
        calls = self.b.codex_manager.call("test/requests", {})
        resume = next(c["params"] for c in calls if c["method"] == "thread/resume")
        self.assertEqual(resume["sandbox"], "read-only")
        self.assertEqual(self.b.codex_thread_options("agent", self.home.name)["sandbox"],
                         "danger-full-access")

    def test_abort_waits_for_terminal_notification(self):
        chat_id = self.new_chat()
        job_id, response = self.send(chat_id, "wait")
        self.assertEqual(response.status_code, 202)
        self.wait(job_id, running=True)
        aborted = self.client.post(
            f"/api/chat/jobs/{job_id}/abort", json={}, headers={"X-Bureau-Request": "1"},
        )
        self.assertEqual(aborted.status_code, 202, aborted.json())
        job = self.wait(job_id)
        self.assertEqual(job["status"], "cancelled")
        self.assertEqual(job["abort_state"], "confirmed")

    def test_failed_turn_and_unsupported_interaction_are_errors(self):
        chat_id = self.new_chat()
        job_id, _ = self.send(chat_id, "fail")
        job = self.wait(job_id)
        self.assertEqual(job["status"], "error")
        self.assertIn("Credito esaurito", job["result"]["error"])
        job_id, _ = self.send(chat_id, "interaction")
        job = self.wait(job_id)
        self.assertEqual(job["status"], "error")
        self.assertIn("Unsupported Codex interactive request", job["result"]["error"])
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.get(f"/api/chat/jobs/{job_id}").json()
        self.assertIn("Richiesta interattiva Codex non supportata", italian["result"]["error"])
        self.assertIn("item/tool/requestUserInput", italian["result"]["error"])
        self.assertIn(chat_id, self.b.codex_manager.blocked_sessions)

    def test_abort_is_not_sent_before_native_turn_started(self):
        chat_id = self.new_chat()
        job_id, response = self.send(chat_id, "not-started")
        self.assertEqual(response.status_code, 202)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            calls = self.b.codex_manager.call("test/requests", {})
            if any(call["method"] == "turn/start" for call in calls):
                break
            time.sleep(0.01)
        headers = {"X-Bureau-Request": "1"}
        response = self.client.post(f"/api/chat/jobs/{job_id}/abort", json={}, headers=headers)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.client.get(f"/api/chat/jobs/{job_id}").json()["abort_state"], "none")
        self.b.codex_manager.call("test/activate", {"threadId": chat_id})
        response = self.client.post(f"/api/chat/jobs/{job_id}/abort", json={}, headers=headers)
        self.assertEqual(response.status_code, 202, response.json())
        self.assertEqual(self.wait(job_id)["status"], "cancelled")

    def test_modes_mcp_and_binary_attachments_are_rejected(self):
        chat_id = self.new_chat()
        for extra in (
            {"mode": "autopilot"}, {"plan": "true"}, {"async": "false"},
            {"mode": "ask", "permissions": '["all"]'}, {"tool_permissions": '["shell"]'},
            {"files": {"files": ("file.bin", b"\x00\x01")}},
        ):
            _, response = self.send(chat_id, **extra)
            self.assertEqual(response.status_code, 400, response.json())
        self.assertEqual(self.client.post(
            f"/api/chats/{chat_id}/copy", json={"cwd": self.home.name},
        ).status_code, 409)
        self.assertEqual(self.client.put(
            f"/api/chats/{chat_id}/permissions",
            json={"mode": "autopilot", "permissions": ["all"]},
        ).status_code, 400)

    def test_validation_error_follows_instance_language(self):
        chat_id = self.new_chat()
        self.client.put("/api/language", json={"language": "en"})
        _, english = self.send(chat_id, plan="true")
        self.client.put("/api/language", json={"language": "it"})
        _, italian = self.send(chat_id, plan="true")
        self.assertEqual(english.status_code, 400)
        self.assertEqual(italian.status_code, 400)
        self.assertEqual(
            english.json()["error"], "Plan and Autopilot are not available with Codex",
        )
        self.assertEqual(
            italian.json()["error"], "Plan e Autopilot non sono disponibili con Codex",
        )
        self.assertEqual(english.json()["code"], italian.json()["code"])

    def test_models_and_availability_errors(self):
        models = self.client.post("/api/command", json={"command": "/model", "provider": "codex"})
        self.assertEqual(models.json()["models"], ["auto", "codex-test"])
        with tempfile.TemporaryDirectory() as home:
            unavailable = isolated_env.create_test_backend(self,
                home=home, codex_bin=str(Path(home) / "missing-codex"),
            )
            unavailable_client = isolated_env.test_client(unavailable)
            isolated_env.login(unavailable_client)
            response = unavailable_client.post(
                "/api/new-chat", json={"provider": "codex"},
            )
            unavailable.codex_manager.close()
        self.assertEqual(response.status_code, 503)
        self.assertIn("CODEX_BIN", response.json()["error"])
        with patch.object(self.b.codex_manager, "call", return_value={"account": None}):
            response = self.client.post("/api/new-chat", json={"provider": "codex"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("codex login", response.json()["error"])

    def test_linux_finds_official_local_install_outside_service_path(self):
        with tempfile.TemporaryDirectory() as home:
            local = Path(home) / ".local" / "bin" / "codex"
            local.parent.mkdir(parents=True)
            local.write_text("codex")
            local.chmod(0o755)
            config = Config.from_environment(
                environ={"CODEX_BIN": "", "HOME": home, "LOCALAPPDATA": home},
                platform_name="linux", home=Path(home), which=lambda _name: None,
            )
            command = config.codex_bin
            self.assertEqual(command, str(local))
            backend = isolated_env.create_test_backend(self, config=config)
            client = isolated_env.test_client(backend)
            isolated_env.login(client)
            with patch.object(backend.subprocess, "run", return_value=subprocess.CompletedProcess(
                        [], 0, stdout="codex-cli test",
                    )) as run, \
                    patch.object(backend.codex_manager, "call",
                                 return_value={"account": {"type": "chatgpt"}}):
                response = client.get("/api/codex/settings")
            self.assertTrue(response.json()["available"])
            self.assertEqual(run.call_args.args[0], [str(local), "--version"])
            local.unlink()
            fallback = Config.from_environment(
                environ={"CODEX_BIN": "", "HOME": home, "LOCALAPPDATA": home},
                platform_name="linux", home=Path(home), which=lambda _name: None,
            )
            self.assertEqual(fallback.codex_bin, "codex")

    def test_codex_override_and_path_take_precedence_over_local_install(self):
        with tempfile.TemporaryDirectory() as home:
            local = Path(home) / ".local" / "bin" / "codex"
            local.parent.mkdir(parents=True)
            local.write_text("codex")
            override = Config.from_environment(
                environ={"CODEX_BIN": "/custom/codex", "HOME": home},
                platform_name="linux", home=Path(home),
                which=lambda _name: "/usr/bin/codex",
            )
            path = Config.from_environment(
                environ={"CODEX_BIN": "", "HOME": home},
                platform_name="linux", home=Path(home),
                which=lambda _name: "/usr/bin/codex",
            )
            self.assertEqual(override.codex_bin, "/custom/codex")
            self.assertEqual(path.codex_bin, "/usr/bin/codex")

    def test_windows_default_path_is_unchanged(self):
        with tempfile.TemporaryDirectory() as home:
            expected = Path(home) / "AppData" / "Local" / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe"
            with patch("bureau.core.config._find_windows_codex_cli", return_value=None):
                config = Config.from_environment(
                    environ={
                        "CODEX_BIN": "", "HOME": home,
                        "LOCALAPPDATA": str(Path(home) / "LocalAppData"),
                    },
                    platform_name="win32", home=Path(home), which=lambda _name: None,
                )
            self.assertEqual(config.codex_bin, str(expected))

    def test_text_and_images_reach_native_turn_and_are_cleaned_up(self):
        chat_id = self.new_chat()
        job_id, response = self.send(chat_id, files=[
            ("files", ("note.txt", b"contenuto allegato")),
            ("files", ("image.png", b"\x89PNG\r\n\x1a\n")),
        ])
        self.assertEqual(response.status_code, 202, response.json())
        self.assertEqual(self.wait(job_id)["status"], "done")
        calls = self.b.codex_manager.call("test/requests", {})
        inputs = next(c["params"]["input"] for c in calls if c["method"] == "turn/start")
        self.assertIn("contenuto allegato", inputs[0]["text"])
        self.assertEqual(inputs[1]["type"], "localImage")
        self.assertFalse(Path(inputs[1]["path"]).exists())

    def test_settings_does_not_expose_account_details(self):
        with patch.object(self.b.subprocess, "run", return_value=subprocess.CompletedProcess(
            [], 0, stdout="codex-cli test",
        )):
            response = self.client.get("/api/codex/settings")
        self.assertTrue(response.json()["available"])
        self.assertEqual(response.json()["auth_method"], "chatgpt")
        self.assertNotIn("email", response.text)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_settings_missing_cli_error_follows_instance_language(self):
        self.client.put("/api/language", json={"language": "en"})
        with patch.object(self.b, "codex_available", return_value=False):
            english = self.client.get("/api/codex/settings").json()
            self.client.put("/api/language", json={"language": "it"})
            italian = self.client.get("/api/codex/settings").json()
        self.assertFalse(english["available"])
        self.assertFalse(italian["available"])
        self.assertEqual(
            english["error"], "Codex CLI not found: install it or configure CODEX_BIN",
        )
        self.assertEqual(
            italian["error"], "Codex CLI non trovato: installalo o configura CODEX_BIN",
        )

    def test_rpc_timeout_and_process_exit_are_explicit(self):
        with self.assertRaises(TimeoutError) as timeout:
            self.b.codex_manager.call("test/no-response", {}, timeout=0.01)
        self.assertEqual(timeout.exception.message, localized_message(
            "rpc.timeout", {"provider": "Codex", "method": "test/no-response"},
        ))
        with self.assertRaises(RuntimeError) as stopped:
            self.b.codex_manager.call("test/exit", {})
        self.assertEqual(stopped.exception.message, localized_message(
            "provider.codex.error.connectionLost",
        ))
        with self.assertRaises(RuntimeError) as unavailable:
            self.b.codex_manager.call("account/read", {})
        self.assertEqual(unavailable.exception.message, stopped.exception.message)

    def test_async_rpc_correlates_out_of_order_and_large_replies(self):
        manager = self.b.codex_manager
        manager.start()

        async def run():
            return await asyncio.gather(
                manager.call_async("test/reverse", {"value": "first"}),
                manager.call_async("test/reverse", {"value": "second"}),
                manager.call_async("test/large", {}),
            )

        first, second, large = manager.host.run(run, timeout=10)
        self.assertEqual((first, second), ("first", "second"))
        self.assertEqual(large["data"], "x" * 300000)

    def test_async_stream_translates_events_on_host_loop(self):
        chat_id = self.new_chat()
        provider = self.b.PROVIDER_REGISTRY.adapter("codex")
        args = provider.create_request(chat_id, "auto", "agent", self.home.name, [])

        async def collect():
            return [
                json.loads(event.removeprefix("data: ").strip())
                async for event in provider.stream_async(args, "ciao", "test-job")
            ]

        events = self.b.codex_manager.host.run(collect, timeout=10)
        self.assertTrue(any(event["type"] == "assistant.message.delta" for event in events))
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(events[-1]["chat_id"], chat_id)

    def test_invalid_stderr_does_not_stop_draining_process_pipe(self):
        manager = self.b.codex_manager
        with patch.object(manager.logger, "warning") as warning:
            self.assertEqual(manager.call("test/invalid-stderr", {}, timeout=10), {"ok": True})
        self.assertTrue(any("\ufffd" in str(call) for call in warning.call_args_list))

    def test_process_exit_unblocks_all_pending_async_calls(self):
        manager = self.b.codex_manager
        manager.start()

        async def run():
            pending = [
                asyncio.create_task(manager.call_async("test/no-response", {}))
                for _ in range(2)
            ]
            await asyncio.sleep(0)
            ending = asyncio.create_task(manager.call_async("test/exit", {}))
            return await asyncio.gather(*pending, ending, return_exceptions=True)

        results = manager.host.run(run, timeout=10)
        self.assertTrue(all(isinstance(result, RuntimeError) for result in results))
        self.assertTrue(all(result.message == localized_message(
            "provider.codex.error.connectionLost",
        ) for result in results))

    def test_close_waits_for_startup_and_reaps_process(self):
        manager = self.b.codex_manager
        entered = threading.Event()
        release = threading.Event()
        closed = threading.Event()
        processes = []
        errors = []
        original_spawn = manager.spawn

        async def delayed_spawn(*args, **kwargs):
            entered.set()
            await asyncio.to_thread(release.wait)
            await original_spawn(*args, **kwargs)
            processes.append(manager.process)

        def start():
            try:
                manager.start()
            except Exception as exc:
                errors.append(exc)

        def close():
            try:
                manager.close()
            except Exception as exc:
                errors.append(exc)
            finally:
                closed.set()

        with patch.object(manager, "spawn", side_effect=delayed_spawn):
            starter = threading.Thread(target=start)
            closer = threading.Thread(target=close)
            starter.start()
            try:
                self.assertTrue(entered.wait(5))
                closer.start()
                self.assertFalse(closed.wait(.1))
            finally:
                release.set()
                starter.join(10)
                if closer.ident is not None:
                    closer.join(10)
        self.assertFalse(starter.is_alive())
        self.assertFalse(closer.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(processes), 1)
        self.assertIsNotNone(processes[0].returncode)
        self.assertIsNone(manager.process)

    def test_pagination_preserves_all_pages(self):
        with patch.object(self.b.codex_manager, "call", side_effect=[
            {"data": [{"id": "first"}], "nextCursor": "next"},
            {"data": [{"id": "second"}], "nextCursor": None},
        ]) as call:
            items = list(self.b.codex_manager.pages("thread/list", {}))
        self.assertEqual([item["id"] for item in items], ["first", "second"])
        self.assertEqual(call.call_args_list[1].args[1]["cursor"], "next")


if __name__ == "__main__":
    if "--fake-server" in sys.argv:
        fake_server()
    else:
        unittest.main()
