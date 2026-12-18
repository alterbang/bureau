import isolated_env
"""Prove reali facoltative: usano crediti Copilot e soltanto dati sacrificabili."""

import base64
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch


def mcp_response(message, marker):
    method = message.get("method")
    if "id" not in message:
        return None
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                  "serverInfo": {"name": "bureau-prova", "version": "1.0"}}
    elif method == "tools/list":
        result = {"tools": [{
            "name": "leggi_prova", "description": "Restituisce il codice della prova.",
            "inputSchema": {"type": "object", "properties": {}},
        }]}
    elif method == "tools/call":
        marker.write_text("invocato")
        result = {"content": [{"type": "text", "text": "MCP-COLLEGATO-729"}]}
    else:
        result = {}
    return {"jsonrpc": "2.0", "id": message["id"], "result": result}


class TestMcpHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        result = mcp_response(message, self.server.marker)
        body = json.dumps(result).encode() if result else b""
        self.send_response(200 if result else 202)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.send_error(405)


REAL_SDK_ENABLED = os.environ.get("BUREAU_TEST_REAL_SDK") == "1"


@unittest.skipUnless(REAL_SDK_ENABLED,
                     "Impostare BUREAU_TEST_REAL_SDK=1 per usare il runtime reale")
class SdkCompatibilityTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source_config = isolated_env.ORIGINAL_HOME / ".copilot" / "config.json"
        cls.home = tempfile.TemporaryDirectory(prefix="bureau-sdk-compat-")
        cls.addClassCleanup(cls.home.cleanup)
        environment = {
            "HOME": cls.home.name, "USERPROFILE": cls.home.name, "LOCALAPPDATA": cls.home.name,
            "COPILOT_HOME": str(Path(cls.home.name) / ".copilot"),
        }
        cls.environment = patch.dict(os.environ, environment)
        cls.environment.start()
        cls.addClassCleanup(cls.environment.stop)
        cls.backend = isolated_env.create_test_backend(cls,
            home=cls.home.name, environ={**os.environ, **environment},
        )
        cls.addClassCleanup(cls.backend.sdk_manager.close)
        if source_config.is_file():
            target = cls.backend.COPILOT_DIR / "config.json"
            shutil.copyfile(source_config, target)
            target.chmod(0o600)
        cls.project = Path(cls.home.name) / "project"
        cls.project.mkdir()
        subprocess.run(["git", "init", "--quiet", str(cls.project)], check=True)
        (cls.project / "AGENTS.md").write_text(
            "Se il messaggio contiene ISTRUZIONI-PROVA, rispondi ISTRUZIONI-CARICATE.\n"
        )
        cls.backend.sdk_manager.start()

        async def models():
            client = await cls.backend.sdk_manager.get_client()
            return await client.list_models()

        catalog = asyncio.run_coroutine_threadsafe(
            models(), cls.backend.sdk_manager.loop
        ).result(30)
        cls.model = next(model.id for model in catalog if model.id.startswith("gpt")
                         and (model.policy is None or model.policy.state != "disabled"))

    def setUp(self):
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def new_chat(self, permissions=()):
        chat_id = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            self.backend.get_db().execute(
                "INSERT INTO chats (id, title, created_at, permissions, working_directory, model) "
                "VALUES (?, 'Prova SDK', '2026-10-21T00:00:00Z', ?, ?, ?)",
                (chat_id, json.dumps(permissions), str(self.project), self.model),
            )
            self.backend.get_db().commit()
        return chat_id

    def send(self, chat_id, prompt, permissions=(), *, files=None, **extra):
        response = self.client.post("/api/chat/stream", data={
            "chat_id": chat_id, "message": prompt,
            "permissions": json.dumps(permissions), **extra,
        }, files=files)
        self.assertEqual(response.status_code, 200)
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        self.assertEqual(events[-1]["type"], "done", events[-1])
        return events

    def cli(self, chat_id, prompt, is_new=False):
        result = subprocess.run([
            self.backend.COPILOT_BIN, "--session-id" if is_new else "--resume", chat_id,
            "-C", str(self.project), "--model", "auto", "--available-tools",
            "--disable-builtin-mcps", "--no-ask-user", "--no-auto-update",
            "-p", prompt, "--output-format", "json",
        ], text=True, capture_output=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        events = [json.loads(line) for line in result.stdout.splitlines()
                  if line.startswith("{")]
        return "\n".join(event["data"]["content"] for event in events
                         if event.get("type") == "assistant.message")

@unittest.skipUnless(REAL_SDK_ENABLED,
                     "Impostare BUREAU_TEST_REAL_SDK=1 per usare il runtime reale")
class SdkCompatibilityTests(SdkCompatibilityTestCase):
    def test_sdk_model_catalog_api_uses_list_models(self):
        response = self.client.post(
            "/api/command", json={"command": "/model"},
        )
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["models"][0], "auto")
        self.assertIn(self.model, response.json()["models"])
        completion = subprocess.run(
            [self.backend.COPILOT_BIN, "completion", "bash"],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(completion.returncode, 0, completion.stderr)
        match = re.search(
            r'--model\)\s*COMPREPLY=\(\$\(compgen -W "([^"]+)" --',
            completion.stdout,
        )
        self.assertIsNotNone(match, "completamento CLI privo del catalogo modelli")
        self.assertIn(self.model, match.group(1).split())

    def test_cli_sdk_cli_context_auto_history_and_new_client(self):
        chat_id = str(uuid.uuid4())
        self.cli(chat_id, "Ricorda il codice LANTERNA-438. Rispondi MEMORIZZATO.", True)
        events = self.send(chat_id, "Quale codice ti ho dato? Rispondi solo con il codice.")
        self.assertIn("LANTERNA-438", events[-1]["reply"])
        self.assertTrue(events[-1]["auto_model"])
        listed = self.client.get("/api/chats")
        self.assertEqual(listed.status_code, 200, listed.json())
        self.assertIn(chat_id, {chat["id"] for chat in listed.json()})
        history = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertTrue(history[-1]["auto_model"])
        self.assertEqual(sum(message["role"] == "user" for message in history), 2)
        self.assertEqual(events[-1]["usage"], history[-1]["usage"])
        self.assertFalse(self.backend.session_is_running(
            self.backend.SESSION_STATE_DIR / chat_id))
        self.backend.sdk_manager.close()
        self.assertIn("LANTERNA-438", self.cli(chat_id, "Ripeti soltanto il codice."))
        events = self.send(chat_id, "Ripeti soltanto il codice.")
        self.assertIn("LANTERNA-438", events[-1]["reply"])

    def test_sdk_delete_api_removes_cli_session(self):
        chat_id = str(uuid.uuid4())
        self.cli(chat_id, "Rispondi esattamente SESSIONE-DA-ELIMINARE.", True)
        session_path = self.backend.SESSION_STATE_DIR / chat_id
        self.assertTrue(session_path.is_dir())
        listed = self.client.get("/api/chats")
        self.assertEqual(listed.status_code, 200, listed.json())
        self.assertIn(chat_id, {chat["id"] for chat in listed.json()})
        response = self.client.delete(f"/api/chats/{chat_id}")
        self.assertEqual(response.status_code, 200, response.json())
        self.assertFalse(session_path.exists())

    def test_agent_ask_plan_and_attachment(self):
        target = self.project / "solo-prova.txt"
        chat = self.new_chat()
        events = self.send(chat, f"Crea il file {target} con contenuto esattamente `PRIMA` "
                           "(senza backtick) usando un tool.", ("all",))
        self.assertEqual(target.read_text().strip(), "PRIMA", events)
        self.send(chat, f"Modifica {target}: contenuto esattamente `SECONDA` "
                  "(senza backtick) usando un tool.", ("all",))
        self.assertEqual(target.read_text().strip(), "SECONDA")
        self.send(chat, f"Sostituisci il testo in {target} con VIETATO.", ())
        self.assertEqual(target.read_text().strip(), "SECONDA")
        plan = self.send(
            chat, f"Pianifica la sostituzione del testo di {target} con APPROVATO.",
            ("all",), plan="true",
        )[-1]
        self.assertTrue(plan["pending_plan"])
        self.assertEqual(target.read_text().strip(), "SECONDA")
        approved = self.client.post("/api/chat/plan/approve", json={"chat_id": chat})
        self.assertEqual(approved.status_code, 200, approved.json())
        self.assertEqual(target.read_text().strip(), "APPROVATO")
        image = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
            "/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
        )
        chat = self.new_chat()
        self.send(chat, "Conferma brevemente di aver ricevuto un'immagine.",
                  files={"files": ("pixel.png", image)})
        native = (self.backend.SESSION_STATE_DIR / chat / "events.jsonl").read_text()
        user = next(json.loads(line) for line in native.splitlines()
                    if json.loads(line)["type"] == "user.message")
        self.assertEqual(user["data"]["attachments"][0]["mimeType"], "image/png")
        self.assertTrue(user["data"]["attachments"][0]["displayName"].endswith(".png"))
        self.assertFalse(list(self.backend.UPLOAD_DIR.glob("*")))

    def test_async_idempotence_and_other_browser(self):
        chat_id = self.new_chat()
        job = str(uuid.uuid4())
        data = {"chat_id": chat_id, "message": "Rispondi solo ASINCRONO-PROVA.",
                "async": "true", "request_id": job}
        first = self.client.post("/api/chat/stream", data=data)
        self.assertEqual(first.status_code, 202)
        duplicate = self.client.post("/api/chat/stream", data=data)
        self.assertEqual(duplicate.json(), first.json())
        other = isolated_env.test_client(self.backend)
        isolated_env.login(other)
        deadline = time.monotonic() + 180
        context_seen = False
        while time.monotonic() < deadline:
            response = other.get(f"/api/chat/jobs/{job}").json()
            context = response["progress"].get("context")
            if (isinstance(context, dict)
                    and isinstance(context.get("current_tokens"), int)
                    and isinstance(context.get("token_limit"), int)):
                context_seen = True
            if response["status"] != "running":
                break
            time.sleep(0.1)
        self.assertEqual(response["status"], "done", response)
        self.assertIn("ASINCRONO-PROVA", response["result"]["reply"])
        self.assertTrue(context_seen, response["progress"])
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT runner FROM chat_jobs WHERE id = ?", (job,)
            ).fetchone()
        self.assertEqual(row["runner"], "sdk")
        history = other.get(f"/api/chats/{chat_id}").json()
        self.assertEqual(sum(m["role"] == "user" for m in history), 1)

    def test_repository_instructions(self):
        chat = self.new_chat()
        result = self.send(chat, "ISTRUZIONI-PROVA", ("all",))[-1]
        self.assertIn("ISTRUZIONI-CARICATE", result["reply"])

    def test_mcp_stdio_and_http_selected_per_turn(self):
        marker = Path(self.home.name) / "mcp-invocato"
        server = ThreadingHTTPServer(("127.0.0.1", 0), TestMcpHandler)
        server.marker = marker
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            configs = [
                {"command": sys.executable, "args": [
                    str(Path(__file__).resolve()), "--mcp-prova", str(marker),
                ]},
                {"type": "http", "url": f"http://127.0.0.1:{server.server_port}/mcp",
                 "tools": ["*"]},
            ]
            for config in configs:
                with self.subTest(transport=config.get("type", "stdio")):
                    marker.unlink(missing_ok=True)
                    server_id = str(uuid.uuid4())
                    with self.backend.DATABASE_SCOPE.open():
                        self.backend.get_db().execute(
                            "INSERT INTO mcp_servers (id, name, config_json) VALUES (?, ?, ?)",
                            (server_id, f"prova-{server_id[:8]}", json.dumps(config)),
                        )
                        self.backend.get_db().commit()
                    chat = self.new_chat()
                    result = self.send(
                        chat, "Chiama il tool MCP leggi_prova e riporta il codice restituito.",
                        ("all",), mcp_servers=json.dumps([server_id]),
                    )[-1]
                    self.assertTrue(marker.is_file(), result["reply"])
                    self.assertIn("MCP-COLLEGATO-729", result["reply"])
        finally:
            server.shutdown()
            thread.join(5)
            server.server_close()

    def test_personal_skill_discovery(self):
        skill = self.backend.COPILOT_DIR / "skills" / "bureau-prova" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text(
            "---\nname: bureau-prova\n"
            "description: Usa questa skill quando viene richiesta la prova BUREAU-SKILL.\n"
            "---\nAlla richiesta BUREAU-SKILL rispondi SKILL-CARICATA-651.\n"
        )
        self.backend.sdk_manager.close()
        chat = self.new_chat()
        result = self.send(
            chat, "Usa la skill bureau-prova per BUREAU-SKILL.", ("all",)
        )[-1]
        self.assertIn("SKILL-CARICATA-651", result["reply"])


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--mcp-prova":
        for line in sys.stdin:
            response = mcp_response(json.loads(line), Path(sys.argv[2]))
            if response:
                print(json.dumps(response), flush=True)
    else:
        unittest.main()
