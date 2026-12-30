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
    interactive = {}
    replies = []
    for line in sys.stdin:
        message = json.loads(line)
        if "method" not in message:
            replies.append(message)
            if "result" in message and message["id"] in interactive:
                chat, active, acknowledge = interactive.pop(message["id"])
                if acknowledge:
                    notify("serverRequest/resolved", {"threadId": chat, "requestId": message["id"]})
                active["status"] = "completed"
                notify("turn/completed", {"threadId": chat, "turn": active})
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
            result = {"data": [{
                "model": "codex-test", "hidden": False, "defaultReasoningEffort": "medium",
                "supportedReasoningEfforts": [{"reasoningEffort": "medium"}, {"reasoningEffort": "high"}],
            }, {"model": "hidden", "hidden": True}], "nextCursor": None}
        elif method == "account/rateLimits/read":
            result = {"rateLimitsByLimitId": {"codex": {
                "primary": {"usedPercent": 21, "resetsAt": int(time.time()) + 500,
                            "windowDurationMins": 300},
                "secondary": {"usedPercent": 75, "resetsAt": 100},
                "credits": {"balance": "private"},
            }}}
        elif method == "thread/start":
            thread_id = str(uuid.uuid4())
            threads[thread_id] = {**thread(thread_id), "cwd": params["cwd"]}
            result = {"thread": threads[thread_id]}
        elif method == "thread/fork":
            source = params["threadId"]
            thread_id = str(uuid.uuid4())
            threads[thread_id] = {
                **thread(thread_id), "cwd": params.get("cwd", threads[source]["cwd"]),
                "forkedFromId": source,
            }
            turns[thread_id] = []
            for turn in turns[source]:
                turns[thread_id].append(turn)
                if turn["id"] == params.get("lastTurnId"):
                    break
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
            if text == "usage":
                for amount, total in [(10, 110), (30, 140), (30, 140)]:
                    notify("thread/tokenUsage/updated", {
                        "threadId": thread_id, "turnId": turn["id"], "tokenUsage": {
                            "modelContextWindow": 500,
                            "last": {"inputTokens": amount, "outputTokens": 3, "totalTokens": amount + 3,
                                     "cachedInputTokens": 5},
                            "total": {"inputTokens": total, "outputTokens": 3 if total == 110 else 6,
                                      "totalTokens": 113 if total == 110 else 146,
                                      "cachedInputTokens": 5 if total == 110 else 10},
                        },
                    })
            if text == "interaction":
                send({"id": "interactive", "method": "item/tool/requestUserInput",
                      "params": {"threadId": thread_id}})
                continue
            if text.startswith("request:"):
                kind = text.split(":")[1]
                details = {"threadId": thread_id, "turnId": turn["id"], "itemId": "tool"}
                rpc = f"item/{kind}/requestApproval"
                if kind in ("question", "secret"):
                    rpc = "item/tool/requestUserInput"
                    details["questions"] = [
                        {"id": "select", "header": "Choice", "question": "Choose",
                         "options": [{"label": "A", "description": "First"}]},
                        {"id": "text", "header": "Text", "question": "Why?",
                         "options": None, "isSecret": kind == "secret"},
                    ]
                elif kind == "commandExecution":
                    details["command"] = "echo hello"
                elif kind == "fileChange":
                    notify("item/started", {**details, "item": {
                        "id": "tool", "type": "fileChange",
                        "changes": [{"path": "a.py", "diff": "+hello"}],
                    }})
                elif kind == "permissions":
                    details["permissions"] = {"network": {"enabled": True}}
                request_id = len(replies)
                interactive[request_id] = thread_id, turn, not text.endswith(":no-ack")
                send({"id": request_id, "method": rpc, "params": details})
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
        elif method == "turn/steer":
            turn = turns[params["threadId"]][-1]
            if params["input"][0]["text"] == "wrong-ack":
                result = {"turnId": "different-turn"}
            elif params["input"][0]["text"] == "no-ack":
                continue
            else:
                result = {"turnId": turn["id"]}
                turn["items"].append({
                    "type": "userMessage", "id": str(uuid.uuid4()),
                    "clientId": params["clientUserMessageId"], "content": params["input"],
                })
        elif method == "test/finish-held":
            turn = turns[params["threadId"]][-1]
            turn["status"] = "completed"
            notify("turn/completed", {"threadId": params["threadId"], "turn": turn})
        elif method == "turn/interrupt":
            turn = turns[params["threadId"]][-1]
            for request_id, (_, active, _) in interactive.items():
                if active is turn:
                    notify("serverRequest/resolved", {"threadId": params["threadId"], "requestId": request_id})
            turn["status"] = "interrupted"
            notify("turn/completed", {"threadId": params["threadId"], "turn": turn})
        elif method == "test/requests":
            result = requests[:-1]
        elif method == "test/replies":
            result = replies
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

    def test_account_limits_are_separate_from_usage_and_omit_expired_windows(self):
        response = self.client.get("/api/statistics/codex/limits")
        self.assertEqual(response.status_code, 200, response.text)
        windows = response.json()["usage_limits"]["windows"]
        self.assertEqual([(item["id"], item["used_percent"]) for item in windows], [("five_hour", 21)])
        self.assertNotIn("private", response.text)
        with patch.object(self.b.codex_manager, "call", return_value={
            "rateLimits": {"primary": {"usedPercent": 0, "resetsAt": None},
                           "secondary": {"usedPercent": True}},
        }):
            limits = self.client.get("/api/statistics/codex/limits").json()["usage_limits"]
        self.assertEqual([(w["used_percent"], w["resets_at"]) for w in limits["windows"]], [(0, None)])

    def test_usage_omits_invalid_cache_and_context(self):
        from providers.codex.models import TurnUsage
        for count, cached in [(0, 0), (10, 11), (10, True), (10, -1)]:
            usage = TurnUsage()
            counters = {"inputTokens": count, "cachedInputTokens": cached, "totalTokens": 99}
            self.assertIsNone(usage.update({"last": counters, "total": counters, "modelContextWindow": 50}))
            self.assertNotIn("cached_percent", usage.message)

    def test_reasoning_catalog_and_turn_usage(self):
        catalog = self.client.post("/api/command", json={"command": "/model", "provider": "codex"}).json()
        self.assertTrue(catalog["reasoning_available"])
        self.assertEqual(catalog["model_options"], {"codex-test": {
            "supported_reasoning_efforts": ["medium", "high"], "default_reasoning_effort": "medium",
        }})
        chat_id = self.new_chat()
        self.assertEqual(self.send(chat_id, reasoning_effort="high")[1].status_code, 400)
        job_id, response = self.send(chat_id, "usage", model="codex-test", reasoning_effort="high")
        self.assertEqual(response.status_code, 202, response.text)
        job = self.wait(job_id)
        usage = job["result"]["message_usage"]
        self.assertEqual(usage, {
            "input_tokens": 40, "output_tokens": 6, "total_tokens": 46,
            "cached_input_tokens": 10, "cached_percent": 25,
        })
        self.assertEqual(job["progress"]["context"], {"current_tokens": 33, "token_limit": 500})
        self.assertEqual(self.client.get(f"/api/chats/{chat_id}/usage-status").json()["context"],
                         job["progress"]["context"])
        history = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertEqual(history[-1]["usage"], usage)
        self.assertIsNone(history[0]["usage"])
        chat = next(c for c in self.client.get("/api/chats").json() if c["id"] == chat_id)
        self.assertEqual(chat["reasoning_effort"], "high")
        calls = self.b.codex_manager.call("test/requests", {})
        self.assertEqual([c["params"]["effort"] for c in calls if c["method"] == "turn/start"], ["high"])
        path = f"/api/chats/{chat_id}/reasoning-effort"
        self.assertEqual(self.client.put(path, json={"reasoning_effort": "low"}).status_code, 400)
        self.assertEqual(self.client.put(path, json={"reasoning_effort": "medium"}).status_code, 200)
        job_id, _ = self.send(chat_id)
        self.assertIsNone(self.wait(job_id)["result"]["message_usage"])
        self.assertIsNone(self.client.get(f"/api/chats/{chat_id}/usage-status").json()["context"])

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

    def test_native_history_restores_activities_and_reasoning_in_order(self):
        self.client.get("/api/chats")
        items = [
            {"id": "r1", "type": "reasoning", "summary": ["First", "Second"], "content": ["Raw"]},
            {"id": "r2", "type": "reasoning", "summary": []},
            {"id": "cmd", "type": "commandExecution", "command": "pwd", "aggregatedOutput": "Raw"},
            {"id": "edit", "type": "fileChange", "changes": [{"path": "a.py", "diff": "Raw"}]},
            {"id": "m", "type": "mcpToolCall", "server": "demo", "tool": "read",
             "arguments": {"payload": "Raw"}},
            {"id": "p", "type": "plan", "text": "Plan"},
            {"id": "a", "type": "agentMessage", "text": "Done"},
        ]
        with patch.object(self.b.codex_manager, "pages", return_value=[{"id": "t", "items": items}]):
            history = self.client.get(f"/api/chats/{EXTERNAL_ID}").json()
        self.assertEqual([m["role"] for m in history], ["thought", "tool", "tool", "tool", "plan", "bot"])
        self.assertEqual(history[0]["content"], "First\n\nSecond")
        self.assertEqual([m["data"]["arguments"] for m in history[1:4]], [
            {"command": "pwd"}, {"path": "a.py"}, {"description": "demo.read"},
        ])
        self.assertNotIn("Raw", json.dumps(history))

    def test_native_copy_forks_full_history_and_sets_destination_and_title(self):
        self.client.get("/api/chats")
        source = f"/api/chats/{EXTERNAL_ID}"
        history = self.client.get(source).json()
        for cwd in (self.home.name, str(Path.cwd())):
            with self.subTest(cwd=cwd):
                response = self.client.post(f"{source}/copy", json={"cwd": cwd})
                self.assertEqual(response.status_code, 200, response.text)
                copied = response.json()
                self.assertNotEqual(copied["chat_id"], EXTERNAL_ID)
                self.assertEqual(self.client.get(f"/api/chats/{copied['chat_id']}").json(), history)
                native = self.b.codex_manager.call("thread/read", {
                    "threadId": copied["chat_id"],
                })["thread"]
                self.assertEqual(native["cwd"], str(Path(cwd).resolve()))
                self.assertEqual(native["name"], copied["title"])
                self.assertEqual(native["name"] == "Chat esterna", cwd == self.home.name)
        calls = self.b.codex_manager.call("test/requests", {})
        forks = [call["params"] for call in calls if call["method"] == "thread/fork"]
        self.assertEqual(len(forks), 2)
        self.assertTrue(all("lastTurnId" not in params for params in forks))
        self.assertTrue(all(params["config"]["features.default_mode_request_user_input"] for params in forks))

    def test_native_copy_never_renames_or_deletes_the_original_on_failure(self):
        self.client.get("/api/chats")
        source = f"/api/chats/{EXTERNAL_ID}"
        provider = self.b.PROVIDER_REGISTRY.adapter("codex")
        with patch.object(provider, "rename", side_effect=RuntimeError("rename failed")):
            response = self.client.post(f"{source}/copy", json={"cwd": self.home.name})
            self.assertEqual(response.status_code, 503)
        self.assertEqual([c["id"] for c in self.client.get("/api/chats").json()], [EXTERNAL_ID])
        with (
            patch.object(self.b.codex_manager, "call", return_value={"thread": {"id": EXTERNAL_ID}}),
            patch.object(provider, "rename") as rename,
            patch.object(provider, "delete_session") as delete,
        ):
            response = self.client.post(f"{source}/copy", json={"cwd": self.home.name})
            self.assertEqual(response.status_code, 503)
            rename.assert_not_called()
            delete.assert_not_called()

    def test_rewind_forks_once_through_previous_turn_without_files(self):
        self.client.get("/api/chats")
        source = f"/api/chats/{EXTERNAL_ID}"
        self.assertEqual(self.client.get(f"{source}/rewind-points").json()["points"], [])
        self.assertEqual(self.wait(self.send(EXTERNAL_ID, "Second")[0])["status"], "done")
        history = self.client.get(source).json()
        points = self.client.get(f"{source}/rewind-points").json()["points"]
        self.assertEqual([p["event_id"] for p in points], [history[2]["event_id"]])
        self.assertFalse(points[0]["can_restore_files"])
        data = {"event_id": history[2]["event_id"], "mode": "conversation"}
        self.assertEqual(self.client.post(f"{source}/rewind/preview", json={
            **data, "mode": "conversation-and-files",
        }).status_code, 409)
        preview = self.client.post(f"{source}/rewind/preview", json=data).json()
        self.assertTrue(preview["fork"])
        self.assertFalse(preview["files_available"])
        self.assertFalse(preview["files"]["available"])
        self.assertEqual(preview["prompt"], "Second")
        request = {**data, "request_id": str(uuid.uuid4()), "revision": preview["revision"]}
        response = self.client.post(f"{source}/rewind", json=request)
        self.assertEqual(response.status_code, 200, response.text)
        new_id = response.json()["result"]["new_chat_id"]
        self.assertEqual(self.client.post(f"{source}/rewind", json=request).json(), response.json())
        self.assertEqual(self.client.get(source).json(), history)
        self.assertEqual(self.client.get(f"/api/chats/{new_id}").json(), history[:2])
        calls = self.b.codex_manager.call("test/requests", {})
        forks = [call["params"] for call in calls if call["method"] == "thread/fork"]
        self.assertEqual([f["lastTurnId"] for f in forks], ["external-turn"])

    def test_rewind_excludes_steers_ambiguous_messages_and_active_turns(self):
        self.client.get("/api/chats")

        def turn(turn_id, *ids):
            return {
                "id": turn_id, "status": "completed", "items": [
                    {"type": "userMessage", "id": item_id,
                     "content": [{"type": "text", "text": item_id}]} for item_id in ids
                ],
            }
        turns = [turn("t1", "repeat"), turn("t2", "prompt", "steer"), turn("t3", "repeat")]
        url = f"/api/chats/{EXTERNAL_ID}/rewind-points"
        with patch.object(self.b.codex_manager, "pages", return_value=turns):
            points = self.client.get(url).json()["points"]
            self.assertEqual([p["event_id"] for p in points], ["prompt"])
            data = {"event_id": "prompt", "mode": "conversation"}
            rewind = f"/api/chats/{EXTERNAL_ID}/rewind"
            preview = self.client.post(f"{rewind}/preview", json=data).json()
            turns[-1]["items"].append({"type": "agentMessage", "text": "Changed"})
            self.assertEqual(self.client.post(rewind, json={
                **data, "revision": preview["revision"], "request_id": str(uuid.uuid4()),
            }).status_code, 409)
            turns[-1]["status"] = "inProgress"
            self.assertEqual(self.client.get(url).json()["points"], [])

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

    def test_steering_requires_matching_ack_and_reuses_client_id_in_history(self):
        chat_id = self.new_chat()
        job_id, _ = self.send(chat_id, "wait")
        self.wait(job_id, running=True)
        turn_id = self.b.codex_manager.turns[chat_id]
        url = f"/api/chat/jobs/{job_id}/steer"
        payload = {"request_id": str(uuid.uuid4()), "text": "aggiungi"}
        try:
            sent = self.client.post(url, json=payload)
            self.assertEqual(sent.status_code, 202, sent.text)
            self.assertEqual(sent.json()["message_id"], payload["request_id"])
            repeated = self.client.post(url, json=payload)
            self.assertEqual(repeated.status_code, 200)
            self.assertEqual(repeated.json(), sent.json())
            for text in ("wrong-ack", "no-ack"):
                data = {"request_id": str(uuid.uuid4()), "text": text}
                with patch.object(self.b.COMPONENTS["bureau.jobs"], "steering_timeout", 0.5):
                    failure = self.client.post(url, json=data)
                self.assertEqual(failure.status_code, 503, failure.text)
                self.assertEqual(self.client.post(url, json=data).json()["status"], "uncertain")
            calls = [c["params"] for c in self.b.codex_manager.call("test/requests", {})
                     if c["method"] == "turn/steer"]
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[0]["expectedTurnId"], turn_id)
            self.assertEqual(calls[0]["threadId"], chat_id)
        finally:
            self.b.codex_manager.call("test/finish-held", {"threadId": chat_id})
            self.wait(job_id)
        history = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertEqual(history[0]["message_id"], payload["request_id"])

    def enqueue(self, chat_id, text):
        response = self.client.post(f"/api/chats/{chat_id}/queue", json={
            "request_id": str(uuid.uuid4()), "text": text,
        })
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["id"]

    def test_queue_preserves_settings_and_records_accepted_failure(self):
        chat_id = self.new_chat()
        job_id, _ = self.send(chat_id, "wait", mode="ask", permissions="[]")
        self.wait(job_id, running=True)
        try:
            with self.b.DATABASE_SCOPE.open():
                db = self.b.get_db()
                db.execute("UPDATE chats SET reasoning_effort = 'high' WHERE id = ?", (chat_id,))
                db.commit()
                ids = [self.enqueue(chat_id, text) for text in ("secondo", "fail")]
                db.execute("UPDATE chats SET mode = 'agent', reasoning_effort = NULL WHERE id = ?",
                           (chat_id,))
                db.commit()
        finally:
            self.b.codex_manager.call("test/finish-held", {"threadId": chat_id})
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            items = self.client.get(f"/api/chats/{chat_id}/queue").json()["items"]
            if [item["status"] for item in items] == ["completed", "failed"]:
                break
            time.sleep(0.01)
        self.assertEqual([item["status"] for item in items], ["completed", "failed"])
        self.assertEqual([item["id"] for item in items], ids)
        self.assertTrue(all(item["message_id"] for item in items))
        starts = [c["params"] for c in self.b.codex_manager.call("test/requests", {})
                  if c["method"] == "turn/start"]
        self.assertEqual([p["input"][0]["text"] for p in starts], ["wait", "secondo", "fail"])
        self.assertEqual(starts[1]["sandboxPolicy"]["type"], "readOnly")
        self.assertEqual(starts[1]["effort"], "high")

    def test_abort_waits_for_terminal_notification(self):
        chat_id = self.new_chat()
        job_id, response = self.send(chat_id, "wait")
        self.assertEqual(response.status_code, 202)
        self.wait(job_id, running=True)
        self.enqueue(chat_id, "non inviare")
        aborted = self.client.post(
            f"/api/chat/jobs/{job_id}/abort", json={}, headers={"X-Bureau-Request": "1"},
        )
        self.assertEqual(aborted.status_code, 202, aborted.json())
        job = self.wait(job_id)
        self.assertEqual(job["status"], "cancelled")
        self.assertEqual(job["abort_state"], "confirmed")
        self.assertEqual(job["queue"][0]["status"], "cancelled")

    def pending_question(self, job_id):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            job = self.client.get(f"/api/chat/jobs/{job_id}").json()
            for item in job["interactions"]:
                if item["status"] == "pending":
                    return item["payload"], f"/api/chat/jobs/{job_id}/interactions/{item['id']}/resolve"
            self.assertEqual(job["status"], "running", job)
            time.sleep(0.01)
        self.fail("Missing Codex question")

    def test_interactive_questions_correlate_choice_and_freeform(self):
        job_id, _ = self.send(self.new_chat(), "request:question")
        question, url = self.pending_question(job_id)
        self.assertEqual(question["choice_descriptions"], {"A": "First"})
        self.assertFalse(question["allow_freeform"])
        self.assertEqual(self.client.post(url, json={
            "action": "answer", "answer": "A", "freeform": False,
        }).status_code, 200)
        question, url = self.pending_question(job_id)
        self.assertTrue(question["allow_freeform"])
        self.assertEqual(self.client.post(url, json={
            "action": "answer", "answer": "Because", "freeform": True,
        }).status_code, 200)
        job = self.wait(job_id)
        self.assertEqual(job["status"], "done")
        self.assertEqual([item["status"] for item in job["interactions"]], ["resolved"] * 2)
        self.assertEqual(self.b.codex_manager.call("test/replies", {}), [{
            "id": 0, "result": {"answers": {"select": {"answers": ["A"]}, "text": {"answers": ["Because"]}}},
        }])

    def test_interactive_approvals_require_opt_in_and_explicit_choice(self):
        chat = self.new_chat()
        saved = self.client.put(f"/api/chats/{chat}/permissions", json={"mode": "on_request", "permissions": []})
        self.assertEqual(saved.status_code, 200, saved.text)
        for kind, detail, answer, expected in (
            ("commandExecution", "echo hello", "allow", {"decision": "accept"}),
            ("fileChange", "a.py", "deny", {"decision": "decline"}),
            ("permissions", "network", "allow", {"permissions": {"network": {"enabled": True}}, "scope": "turn"}),
            ("permissions", "network", "deny", {"permissions": {}, "scope": "turn"}),
        ):
            job_id, response = self.send(chat, f"request:{kind}", mode="on_request", permissions="[]")
            self.assertEqual(response.status_code, 202, response.text)
            question, url = self.pending_question(job_id)
            self.assertIn(detail, question["question"])
            self.assertEqual(self.client.post(url, json={
                "action": "answer", "answer": "allow", "freeform": True,
            }).status_code, 400)
            self.assertEqual(self.client.post(url, json={
                "action": "answer", "answer": answer, "freeform": False,
            }).status_code, 200)
            self.assertEqual(self.wait(job_id)["status"], "done")
            self.assertEqual(self.b.codex_manager.call("test/replies", {})[-1]["result"], expected)
        calls = self.b.codex_manager.call("test/requests", {})
        start = next(c["params"] for c in calls if c["method"] == "turn/start")
        self.assertEqual(start["sandboxPolicy"]["type"], "readOnly")
        self.assertEqual(start["approvalPolicy"], "on-request")
        self.assertEqual(start["approvalsReviewer"], "user")
        reopened = self.client.get(f"/api/chats/{chat}")
        self.assertEqual(reopened.headers["X-Bureau-Mode"], "on_request")
        listed = next(c for c in self.client.get("/api/chats").json() if c["id"] == chat)
        self.assertEqual((listed["mode"], listed["permissions"]), ("on_request", []))
        job_id, _ = self.send(chat, "request:commandExecution", mode="ask", permissions="[]")
        self.assertEqual(self.wait(job_id)["interactions"], [])
        self.assertEqual(self.b.codex_manager.call("test/replies", {})[-1]["result"], {"decision": "decline"})

    def test_interactive_missing_ack_is_not_confirmation_or_retry(self):
        job_id, _ = self.send(self.new_chat(), "request:commandExecution:no-ack",
                              mode="on_request", permissions="[]")
        _, url = self.pending_question(job_id)
        decision = {"action": "answer", "answer": "allow", "freeform": False}
        self.assertEqual(self.client.post(url, json=decision).status_code, 200)
        item = self.wait(job_id)["interactions"][0]
        self.assertEqual(item["status"], "interrupted")
        self.assertIsNotNone(item["delivered_at"])
        self.assertIsNone(item["confirmed_at"])
        self.assertEqual(self.client.post(url, json=decision).status_code, 409)
        self.assertEqual(len(self.b.codex_manager.call("test/replies", {})), 1)

    def test_interactive_expiry_abort_and_secret_are_never_grants(self):
        manager = self.b.codex_manager
        with patch.object(manager, "human_request_timeout", 0.05):
            job_id, _ = self.send(self.new_chat(), "request:commandExecution", mode="on_request", permissions="[]")
            job = self.wait(job_id)
            self.assertEqual(job["status"], "error")
            self.assertEqual(job["interactions"][0]["status"], "expired")
        job_id, _ = self.send(self.new_chat(), "request:question")
        _, url = self.pending_question(job_id)
        aborted = self.client.post(f"/api/chat/jobs/{job_id}/abort", json={}, headers={"X-Bureau-Request": "1"})
        self.assertEqual(aborted.status_code, 202)
        job = self.wait(job_id)
        self.assertEqual(job["status"], "cancelled")
        self.assertEqual(job["interactions"][0]["status"], "interrupted")
        self.assertEqual(self.client.post(url, json={
            "action": "answer", "answer": "A", "freeform": False,
        }).status_code, 409)
        job_id, _ = self.send(self.new_chat(), "request:secret")
        job = self.wait(job_id)
        self.assertEqual(job["status"], "error")
        self.assertEqual(job["interactions"], [])
        job_id, _ = self.send(self.new_chat(), "request:permissions", mode="on_request", permissions="[]")
        _, url = self.pending_question(job_id)
        self.assertEqual(self.client.post(url, json={"action": "cancel"}).status_code, 200)
        job = self.wait(job_id)
        self.assertEqual(job["status"], "error")
        self.assertEqual(job["interactions"][0]["status"], "cancelled")
        self.assertTrue(all("error" in reply for reply in manager.call("test/replies", {})))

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
        steer = self.client.post(f"/api/chat/jobs/{job_id}/steer", json={
            "request_id": str(uuid.uuid4()), "text": "troppo presto",
        }, headers=headers)
        self.assertEqual(steer.status_code, 409)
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
