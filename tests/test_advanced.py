import isolated_env
from contextlib import closing
import json
import sys
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch

from fake_sdk import FakeSdk


class ChatFeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        self.enterContext(patch.object(self.backend, "codex_available", return_value=False))
        self.sdk = FakeSdk(self.backend).install(self, streaming=True)
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def events(self, response):
        return [json.loads(line.removeprefix("data: "))
                for line in response.text.splitlines()
                if line.startswith("data: ")]

    def test_stream_handles_chat_requests_and_old_endpoint_is_removed(self):
        res = self.client.post("/api/chat/stream", data={
            "message": "ciao", "permissions": "[]"
        }, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("Content-Encoding", res.headers)
        events = self.events(res)
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(events[-1]["reply"], "Risposta")
        self.assertEqual(events[-1]["usage"], {"ai_credits": 1})
        self.assertIn("tool.execution_start", [event["type"] for event in events])
        chat_id = events[-1]["chat_id"]
        self.assertEqual([row["role"] for row in self.client.get(
            f"/api/chats/{chat_id}").json()], ["user", "bot"])
        self.assertIsInstance(self.sdk.requests[-1], self.backend.SdkChatRequest)
        self.assertEqual(self.client.post("/api/chat", json={
            "message": "old endpoint"
        }).status_code, 405)

    def test_sdk_reasoning_events_are_streamed_and_rendered_in_history(self):
        response = self.client.post("/api/chat/stream", data={
            "message": "thought test", "permissions": "[]",
        })
        self.assertEqual(response.status_code, 200)
        events = self.events(response)
        self.assertIn(
            ("assistant.reasoning.delta", "Analizzo il file"),
            [(event["type"], event.get("content")) for event in events],
        )
        self.assertIn(
            ("assistant.reasoning", "Ho analizzato il file."),
            [(event["type"], event.get("content")) for event in events],
        )
        chat_id = events[-1]["chat_id"]
        self.assertEqual(
            [message["role"] for message in self.client.get(
                f"/api/chats/{chat_id}").json()],
            ["user", "thought", "bot"],
        )

    def test_sdk_reasoning_text_fallback_is_streamed_and_rendered_once(self):
        response = self.client.post("/api/chat/stream", data={
            "message": "thought fallback", "permissions": "[]",
        })
        self.assertEqual(response.status_code, 200)
        events = self.events(response)
        thought_events = [event for event in events
                          if event["type"] == "assistant.reasoning"]
        self.assertEqual(
            [event["content"] for event in thought_events],
            ["Ho analizzato il file."],
        )
        chat_id = events[-1]["chat_id"]
        history = self.client.get(f"/api/chats/{chat_id}")
        self.assertEqual(
            [(message["role"], message["content"]) for message in history.json()],
            [
                ("user", "thought fallback"),
                ("thought", "Ho analizzato il file."),
                ("bot", "Risposta"),
            ],
        )

    def test_plan_requires_explicit_approval(self):
        self.assertEqual(self.client.post("/api/chat/plan/approve",
                                          json={}).status_code, 409)
        result = self.events(self.client.post("/api/chat/stream", data={
            "message": "progetto", "permissions": '["all"]',
            "plan": "true"
        }))[-1]
        self.assertTrue(result["pending_plan"])
        request = self.sdk.requests[-1]
        self.assertTrue(request.plan)
        self.assertEqual(self.client.post("/api/chat/stream", data={
            "message": "ancora"
        }).status_code, 409)
        approved = self.client.post("/api/chat/plan/approve", json={})
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["reply"], "Risposta")
        request = self.sdk.requests[-1]
        self.assertEqual(request.mode, "agent")
        self.assertFalse(request.is_new)
        self.assertEqual(request.permissions, ("all",))
        chat = next(c for c in self.client.get("/api/chats").json()
                    if c["id"] == result["chat_id"])
        self.assertFalse(chat["pending_plan"])
        self.assertEqual([m["role"] for m in self.client.get(
            f"/api/chats/{result['chat_id']}").json()], ["user", "bot", "user", "bot"])

    def test_autopilot_grants_all_permissions_and_sets_sdk_mode(self):
        result = self.events(self.client.post("/api/chat/stream", data={
            "message": "completa il lavoro", "permissions": '["all"]',
            "mode": "autopilot",
        }))[-1]
        self.assertEqual(result["type"], "done")
        request = self.sdk.requests[-1]
        self.assertEqual(request.permissions, ("all",))
        self.assertEqual(request.mode, "autopilot")
        with self.backend.DATABASE_SCOPE.open():
            mode = self.backend.get_db().execute(
                "SELECT mode FROM chats WHERE id = ?", (result["chat_id"],)
            ).fetchone()["mode"]
        self.assertEqual(mode, "autopilot")
        changed = self.client.put(
            f"/api/chats/{result['chat_id']}/permissions",
            json={"permissions": ["all"], "mode": "agent"},
        )
        self.assertEqual(changed.status_code, 200)
        with self.backend.DATABASE_SCOPE.open():
            mode = self.backend.get_db().execute(
                "SELECT mode FROM chats WHERE id = ?", (result["chat_id"],)
            ).fetchone()["mode"]
        self.assertEqual(mode, "agent")

    def test_plan_cancellation_allows_following_message(self):
        plan = self.events(self.client.post("/api/chat/stream", data={
            "message": "piano", "plan": "true"
        }))[-1]
        self.assertEqual(self.client.post("/api/chat/plan/cancel",
                                          json={}).status_code, 200)
        self.assertEqual(self.events(self.client.post("/api/chat/stream", data={
            "message": "riprendi"
        }))[-1]["type"], "done")
        self.assertEqual([message["role"] for message in self.client.get(
            f"/api/chats/{plan['chat_id']}").json()], ["user", "bot", "user", "bot"])

    def test_mcp_and_granular_permissions(self):
        invalid = self.client.post("/api/mcp-servers", json={
            "name": "test", "config": {"command": "sh -c echo fail"}
        })
        self.assertEqual(invalid.status_code, 400)
        native = self.client.post("/api/mcp-servers", json={
            "name": "native", "config": {
                "command": sys.executable, "args": [], "env": {}
            }
        })
        self.assertEqual(native.status_code, 201)
        self.assertEqual(self.client.delete(
            f"/api/mcp-servers/{native.json()['id']}").status_code, 200)
        invalid_http = self.client.post("/api/mcp-servers", json={
            "name": "invalid-http", "config": {
                "type": "http", "url": "http://example.com/api/mcp"
            }
        })
        self.assertEqual(invalid_http.status_code, 400)
        created = self.client.post("/api/mcp-servers", json={
            "name": "test", "config": {
                "command": "/bin/cat", "args": [], "env": {}
            }
        })
        self.assertEqual(created.status_code, 201)
        server_id = created.json()["id"]
        created_chat = self.events(self.client.post("/api/chat/stream", data={
            "message": "prima"
        }))[-1]["chat_id"]
        self.assertEqual(self.client.put(
            f"/api/chats/{created_chat}/mcp-servers",
            json={"servers": [server_id]}).status_code, 200)
        self.assertEqual(self.client.put(
            f"/api/chats/{created_chat}/tool-permissions",
            json={"tools": ["shell(git status)"]}).status_code, 200)
        self.assertEqual(self.client.put(
            f"/api/chats/{created_chat}/tool-permissions",
            json={"tools": ["shell(; rm -rf /)"]}).status_code, 400)
        response = self.events(self.client.post("/api/chat/stream", data={
            "message": "lavoro", "permissions": '["all"]',
            "mcp_servers": json.dumps([server_id]),
            "tool_permissions": '["shell(git status)"]'
        }))[-1]
        self.assertEqual(response["type"], "done")
        request = self.sdk.requests[-1]
        self.assertEqual(request.tools, ("shell(git status)",))
        self.assertEqual(request.servers["test"]["command"], "/bin/cat")
        self.assertFalse(list(self.backend.CONFIG_DIR.glob("bureau-mcp-*.json")))
        http_config = {
            "type": "http",
            "url": "https://learn.microsoft.com/api/mcp",
            "headers": {"X-Test": "value"},
            "tools": ["*"],
        }
        http_server = self.client.post("/api/mcp-servers", json={
            "name": "microsoft-docs", "config": http_config
        })
        self.assertEqual(http_server.status_code, 201)
        http_server_id = http_server.json()["id"]
        http_result = self.events(self.client.post("/api/chat/stream", data={
            "message": "cerca nei docs", "permissions": '["all"]',
            "mcp_servers": json.dumps([http_server_id]),
        }))[-1]
        self.assertEqual(http_result["type"], "done")
        request = self.sdk.requests[-1]
        self.assertEqual(request.servers["microsoft-docs"], http_config)
        self.assertFalse(list(self.backend.CONFIG_DIR.glob("bureau-mcp-*.json")))
        self.assertEqual(self.client.put(f"/api/mcp-servers/{server_id}", json={
            "enabled": False
        }).status_code, 200)
        servers = {server["id"]: server
                   for server in self.client.get("/api/mcp-servers").json()}
        self.assertFalse(servers[server_id]["enabled"])
        self.assertEqual(self.client.request("DELETE",
            f"/api/mcp-servers/{server_id}", json={}
        ).status_code, 200)
        self.assertEqual(self.client.request("DELETE",
            f"/api/mcp-servers/{http_server_id}", json={}
        ).status_code, 200)
        self.assertEqual(self.client.get("/api/mcp-servers").json(), [])

    def test_fleet_request_is_rejected(self):
        response = self.client.post("/api/chat/stream", data={
            "message": "lavoro", "fleet": "true"
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), {
            "error": "Fleet is not supported", "code": "chat.invalid_request",
        })

    def test_new_chat_stores_tool_and_server_selections_on_first_turn(self):
        server_id = self.client.post("/api/mcp-servers", json={
            "name": "first", "config": {
                "command": "/bin/cat", "args": [], "env": {}
            }
        }).json()["id"]
        result = self.events(self.client.post("/api/chat/stream", data={
            "message": "usa tool", "permissions": '["all"]',
            "mcp_servers": json.dumps([server_id]),
            "tool_permissions": json.dumps(["url(github.com)"])
        }))[-1]
        self.assertEqual(result["type"], "done")
        request = self.sdk.requests[-1]
        self.assertEqual(request.tools, ("url(github.com)",))
        chat = next(chat for chat in self.client.get("/api/chats").json()
                    if chat["id"] == result["chat_id"])
        self.assertEqual(chat["mcp_servers"], [server_id])
        self.assertEqual(chat["tool_permissions"], ["url(github.com)"])

    def test_commands_and_skills(self):
        self.assertEqual(isolated_env.test_client(self.backend).get("/api/skills").status_code, 401)
        with patch.object(self.backend.subprocess, "run") as cli:
            cli.return_value.returncode = 0
            cli.return_value.stdout = "[]"
            self.assertEqual(self.client.get("/api/skills").json(),
                             {"skills": [], "plugins": []})
        self.assertEqual(self.client.post("/api/command", json={
            "command": "/help"
        }).status_code, 200)
        self.assertEqual(self.client.post("/api/command", json={
            "command": "/unsupported"
        }).status_code, 400)
        without_flag = self.client.post("/api/chat/stream", data={
            "message": "senza flag"
        })
        self.assertEqual(without_flag.status_code, 200)
        self.assertEqual(isolated_env.test_client(self.backend).post("/api/chat/stream", data={
            "message": "non autenticato"
        }).status_code, 401)

    def test_cwd_command_is_used_for_new_chat_and_persisted(self):
        working_directory = Path(self.home.name) / "project with spaces"
        working_directory.mkdir()
        new_chat = self.client.post("/api/new-chat")
        chat_id = new_chat.json()["chat_id"]
        result = self.client.post("/api/command", json={
            "command": f"/cwd {working_directory}", "chat_id": chat_id
        })
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["cwd"], str(working_directory.resolve()))
        self.assertIs(result.json()["in_bureau"], False)
        service_directory = self.backend.SERVICE_DIRECTORY
        for directory, expected in (
            (service_directory, True), (service_directory / "docs", True),
            (service_directory.parent, False), (None, False),
        ):
            self.assertIs(self.backend.in_bureau_directory(directory), expected)

        response = self.client.post("/api/chat/stream", data={
            "message": "prova directory", "chat_id": chat_id, "permissions": "[]"
        })
        self.assertEqual(self.events(response)[-1]["type"], "done")
        request = self.sdk.requests[-1]
        self.assertEqual(request.working_directory, str(working_directory.resolve()))

        current = self.client.post("/api/command", json={
            "command": "/cwd", "chat_id": chat_id
        })
        self.assertEqual(current.status_code, 200)
        self.assertEqual(current.json()["cwd"], str(working_directory.resolve()))

    def test_new_chat_inherits_working_directory_of_open_chat(self):
        working_directory = Path(self.home.name) / "progetto ereditato"
        working_directory.mkdir()
        source_id = self.client.post("/api/new-chat").json()["chat_id"]
        self.client.post("/api/command", json={
            "command": f"/cwd {working_directory}", "chat_id": source_id
        })

        default_chat = self.client.post("/api/new-chat", json={"provider": "cli"})
        self.assertEqual(default_chat.json()["cwd"], str(Path.cwd()))

        inherited = self.client.post("/api/new-chat", json={
            "provider": "cli", "source_chat_id": source_id,
        })
        self.assertEqual(inherited.json()["cwd"], str(working_directory.resolve()))
        chat_id = inherited.json()["chat_id"]
        self.assertEqual(self.client.post("/api/command", json={
            "command": "/cwd", "chat_id": chat_id
        }).json()["cwd"], str(working_directory.resolve()))

        response = self.client.post("/api/chat/stream", data={
            "message": "prova eredità", "chat_id": chat_id, "permissions": "[]"
        })
        self.assertEqual(self.events(response)[-1]["type"], "done")
        self.assertEqual(self.sdk.requests[-1].working_directory,
                         str(working_directory.resolve()))

        self.assertEqual(self.client.post("/api/new-chat", json={
            "provider": "cli", "source_chat_id": "non-un-uuid",
        }).status_code, 400)

    def test_new_chat_uses_selected_folder_instead_of_open_chat(self):
        source_directory = Path(self.home.name) / "source project"
        selected_directory = Path(self.home.name) / "selected project"
        source_directory.mkdir(exist_ok=True)
        selected_directory.mkdir(exist_ok=True)
        source_id = self.client.post("/api/new-chat").json()["chat_id"]
        self.client.post("/api/command", json={
            "command": f"/cwd {source_directory}", "chat_id": source_id,
        })
        response = self.client.post("/api/new-chat", json={
            "provider": "cli", "source_chat_id": source_id,
            "cwd": str(selected_directory),
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["cwd"], str(selected_directory.resolve()))
        chat_id = response.json()["chat_id"]
        response = self.client.post("/api/chat/stream", data={
            "message": "test selected directory", "chat_id": chat_id, "permissions": "[]",
        })
        self.assertEqual(self.events(response)[-1]["type"], "done")
        self.assertEqual(self.sdk.requests[-1].working_directory, str(selected_directory.resolve()))

        for invalid in ("", "relative/path", str(selected_directory / "missing"), "\x00", 42):
            with self.subTest(cwd=invalid):
                response = self.client.post("/api/new-chat", json={"cwd": invalid})
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())

    def test_migration_preserves_existing_chats(self):
        legacy_path = Path(self.home.name) / "legacy.db"
        with closing(sqlite3.connect(legacy_path)) as db, db:
            db.execute("CREATE TABLE chats (id TEXT PRIMARY KEY, title TEXT NOT NULL, "
                       "created_at TEXT NOT NULL)")
            db.execute("INSERT INTO chats VALUES ('originale', 'Titolo', '2026-01-01')")
            db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, chat_id TEXT NOT NULL, "
                       "role TEXT NOT NULL, content TEXT NOT NULL, ts TEXT NOT NULL, model TEXT)")
            db.execute("INSERT INTO messages (chat_id, role, content, ts, model) "
                       "VALUES ('originale', 'bot', 'Risposta legacy', '2026-01-01', 'gpt-legacy')")
        migration_backend = isolated_env.create_test_backend(self,
            config=replace(self.backend.CONFIG, db_path=legacy_path),
        )
        self.addCleanup(migration_backend.sdk_manager.close)
        with closing(sqlite3.connect(legacy_path)) as db, db:
            chat = db.execute(
                "SELECT title, model, mcp_servers, tool_permissions, pending_plan, mode "
                "FROM chats"
            ).fetchone()
            self.assertEqual(
                chat, ("Sessione Copilot", "gpt-legacy", "[]", "[]", None, "ask")
            )
            self.assertIsNone(db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'messages'"
            ).fetchone())

    def test_chat_history_comes_from_native_session_events(self):
        chat_id = self.events(self.client.post("/api/chat/stream", data={
            "message": "messaggio recente"
        }))[-1]["chat_id"]
        session_dir = self.backend.SESSION_STATE_DIR / chat_id
        session_dir.mkdir(parents=True, exist_ok=True)
        events = [
            {"type": "user.message", "timestamp": "2026-01-01T00:00:00+00:00",
             "data": {"content": "messaggio recente"}},
            {"type": "assistant.message", "timestamp": "2026-01-01T00:00:01+00:00",
             "data": {"content": "risposta nativa", "model": "gpt-test"}},
        ]
        (session_dir / "events.jsonl").write_text(
            "".join(json.dumps(event) + "\n" for event in events)
        )
        messages = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertEqual([message["content"] for message in messages],
                         ["messaggio recente", "risposta nativa"])
        self.assertEqual([message["role"] for message in messages], ["user", "bot"])


if __name__ == "__main__":
    unittest.main()
