import isolated_env
import base64
from dataclasses import replace
import gzip
import http.server
import io
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
import uuid
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fake_sdk import FakeSdk


class BureauTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.backend = isolated_env.create_test_backend(self,
            home=self.tempdir.name, password="test-password",
        )
        self.config_dir = self.backend.CONFIG.config_dir
        self.backend.SESSION_STATE_DIR.mkdir(parents=True, exist_ok=True)
        if self._testMethodName.startswith(("test_git", "test_github")):
            self.install_git_service()
        self.enterContext(patch.object(self.backend, "codex_available", return_value=False))
        self.enterContext(patch.object(self.backend, "claude_native_sessions", return_value=[]))
        FakeSdk(self.backend).install(self)
        self.backend.CHAT_TRANSFER_SERVICE.secret_file.unlink(missing_ok=True)
        self.backend.CHAT_TRANSFER_SERVICE.secret_store.key_file.unlink(missing_ok=True)
        self.client = isolated_env.test_client(self.backend)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("DELETE FROM chat_jobs")
            db.execute("DELETE FROM mcp_servers")
            db.execute("DELETE FROM chats")
            db.execute("DELETE FROM native_session_cache")
            db.execute(
                "DELETE FROM bureau_settings WHERE key IN "
                "('chat_transfer_directory', 'chat_transfer_revision')"
            )
            db.execute("DELETE FROM bureau_settings WHERE key = 'github_default_user'")
            db.execute(
                "INSERT INTO bureau_settings (key, value) VALUES "
                "('autoname_runner', 'studio'), "
                "('commit_message_runner', 'studio')"
            )
            db.commit()
        self.assertEqual(self.client.post(
            "/api/login", json={"password": "test-password"}
        ).status_code, 200)
        self.assertEqual(self.client.put(
            "/api/language", json={"language": "it"},
        ).status_code, 200)

    def install_git_service(
        self, *, run_process=None, environment=None, generate_commit_message=None,
    ):
        service = self.backend.GIT_SERVICE
        if run_process is not None:
            service.run_process = run_process
        if environment is not None:
            service.environment = environment
        if generate_commit_message is not None:
            service.generate_commit_message = generate_commit_message
        return service

    def configure_chat_transfer_service(self, config):
        service = self.backend.CHAT_TRANSFER_SERVICE
        previous = service.__dict__.copy()
        configured = self.backend.create_chat_transfer_service(config)
        service.__dict__.update(configured.__dict__)

        def restore():
            service.__dict__.clear()
            service.__dict__.update(previous)

        self.addCleanup(restore)
        return service

    @staticmethod
    def git_environment(**overrides):
        environment = {**os.environ, "GH_TOKEN": "", "GITHUB_TOKEN": ""}
        environment.update(overrides)
        return environment

    def insert_chat(self, chat_id=None, title="Chat"):
        chat_id = chat_id or str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at) VALUES (?, ?, ?)",
                (chat_id, title, "2026-01-01T00:00:00+00:00"),
            )
            db.commit()
        return chat_id

    def select_chat(self, chat_id):
        isolated_env.select_chat(self.client, chat_id)

    def test_login_and_missing_chat(self):
        anonymous = isolated_env.test_client(self.backend)
        unauthenticated = anonymous.get("/api/chats")
        self.assertEqual(unauthenticated.status_code, 401)
        self.assertEqual(unauthenticated.json()["code"], "chat.unauthorized")
        self.assertEqual(
            anonymous.post("/api/login", json={"password": "wrong"}).status_code, 401
        )
        missing = self.client.get(f"/api/chats/{uuid.uuid4()}")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["code"], "chat.not_found")

    def test_instruction_sources_are_private_ordered_and_session_specific(self):
        chat_id = self.insert_chat()
        endpoint = f"/api/chats/{chat_id}/instructions"
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.get(endpoint).status_code, 401)
        self.assertEqual(self.client.get("/api/chats/missing/instructions").status_code, 404)
        self.assertEqual(self.client.get(endpoint).json(), {"status": "not_recorded"})

        get_sources = AsyncMock(return_value=SimpleNamespace(sources=[
            SimpleNamespace(
                source_path=str(Path.home() / ".copilot" / "copilot-instructions.md"),
                apply_to=None, default_disabled=False, content="not exposed",
            ),
            SimpleNamespace(
                source_path="AGENTS.md",
                apply_to=None, default_disabled=False, content="never exposed",
            ),
            SimpleNamespace(
                source_path=".github/instructions/ui.instructions.md",
                apply_to=["ui/**"], default_disabled=True, content="never exposed",
            ),
        ]))
        handle = SimpleNamespace(rpc=SimpleNamespace(
            instructions=SimpleNamespace(get_sources=get_sources),
        ))
        manager = self.backend.sdk_manager
        self.backend.ASYNC_HOST.run(lambda: manager.record_instruction_sources(chat_id, handle))
        response = self.client.get(endpoint)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertEqual(response.json(), {"status": "available", "sources": [
            {"path": "~/.copilot/copilot-instructions.md",
             "conditional": False, "disabled_by_default": False},
            {"path": "./AGENTS.md", "conditional": False, "disabled_by_default": False},
            {"path": "./.github/instructions/ui.instructions.md",
             "conditional": True, "disabled_by_default": True},
        ]})

        other = self.insert_chat()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("UPDATE chats SET provider = 'studio' WHERE id = ?", (other,))
            db.commit()
        self.assertEqual(
            self.client.get(f"/api/chats/{other}/instructions").json(),
            {"status": "unsupported"},
        )

    def test_running_job_rejects_another_chat_request(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        job_id = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid) "
                "VALUES (?, ?, 'running', ?)",
                (job_id, chat_id, os.getpid()),
            )
            db.commit()
        result = self.client.post("/api/chat/stream", data={"message": "ciao",
                                          "permissions": "[]"})
        self.assertEqual(result.status_code, 409)
        self.assertIn("error", result.json())
        folder = self.backend.SESSION_STATE_DIR / chat_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "workspace.yaml").write_text(
            "name: webchat:Attiva\ncreated_at: 2026-01-01T00:00:00+00:00\n"
        )
        (folder / "events.jsonl").write_text(json.dumps({
            "type": "user.message", "data": {"content": "Ciao"},
            "timestamp": "2026-01-01T00:00:00+00:00",
        }) + "\n")
        listed = next(chat for chat in self.client.get("/api/chats").json()
                      if chat["id"] == chat_id)
        self.assertTrue(listed["running"])
        self.assertEqual(listed["job_id"], job_id)

    def test_pin_chat_is_listed_and_validated(self):
        chat_id = self.insert_chat()
        folder = self.backend.SESSION_STATE_DIR / chat_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "workspace.yaml").write_text(
            "name: webchat:Fissata\ncreated_at: 2026-01-01T00:00:00+00:00\n"
        )
        (folder / "events.jsonl").write_text(json.dumps({
            "type": "user.message", "data": {"content": "Ciao"},
            "timestamp": "2026-01-01T00:00:00+00:00",
        }) + "\n")

        def listed():
            return next(chat for chat in self.client.get("/api/chats").json()
                        if chat["id"] == chat_id)

        self.assertFalse(listed()["pinned"])
        url = f"/api/chats/{chat_id}/pin"
        for payload in ({}, {"pinned": "true"}, {"pinned": 1}, []):
            self.assertEqual(self.client.put(url, json=payload).status_code, 400)
        self.assertEqual(self.client.put(
            f"/api/chats/{uuid.uuid4()}/pin", json={"pinned": True}
        ).status_code, 404)
        result = self.client.put(url, json={"pinned": True})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {"pinned": True})
        self.assertTrue(listed()["pinned"])
        self.assertEqual(self.client.put(url, json={"pinned": False}).status_code, 200)
        self.assertFalse(listed()["pinned"])

        self.assertFalse(listed()["unread"])
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid, unread) "
                "VALUES (?, ?, 'done', ?, 1)", (str(uuid.uuid4()), chat_id, os.getpid()),
            )
            db.commit()
        self.assertTrue(listed()["unread"])
        self.assertEqual(self.client.put(f"/api/chats/{chat_id}/read", json={}).status_code, 200)
        self.assertFalse(listed()["unread"])

    def test_new_copilot_chat_defaults_to_agent_and_model_changes_preserve_mode(self):
        created = self.client.post("/api/new-chat", json={"provider": "copilot"})
        self.assertEqual(created.status_code, 200)
        chat_id = created.json()["chat_id"]
        for mode, permissions in (("agent", ["all"]), ("ask", [])):
            if mode == "ask":
                saved = self.client.put(
                    f"/api/chats/{chat_id}/permissions",
                    json={"mode": mode, "permissions": permissions},
                )
                self.assertEqual(saved.status_code, 200)
            for model in ("auto", "gpt-6.3-astra"):
                result = self.client.post("/api/command", json={"command": f"/model {model}"})
                self.assertEqual(result.status_code, 200)
                with self.backend.DATABASE_SCOPE.open():
                    row = self.backend.get_db().execute(
                        "SELECT mode, permissions FROM chats WHERE id = ?", (chat_id,),
                    ).fetchone()
                self.assertEqual((row["mode"], json.loads(row["permissions"])), (mode, permissions))

    def test_model_selection_updates_current_chat_and_help_lists_only_slash_commands(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        result = self.client.post("/api/command", json={"command": "/model gpt-6-sol"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["model"], "gpt-6-sol")
        help_response = self.client.post("/api/command", json={"command": "/help"})
        self.assertEqual(help_response.status_code, 200)
        self.assertIn("/cwd", help_response.json()["reply"])
        self.assertIn("/git commit", help_response.json()["reply"])
        self.assertIn("pull", help_response.json()["reply"])
        self.assertIn("push|status", help_response.json()["reply"])
        self.assertNotIn("/usage", help_response.json()["reply"])
        self.assertNotIn("/model <modello>", help_response.json()["reply"])
        self.assertNotIn("/copy", help_response.json()["reply"])
        with self.backend.DATABASE_SCOPE.open():
            model = self.backend.get_db().execute(
                "SELECT model FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()["model"]
        self.assertEqual(model, "gpt-6-sol")
        self.assertEqual(
            self.client.post("/api/command", json={"command": "/usage"}).status_code,
            400,
        )

    def test_git_release_routes_confirmation_with_optional_version(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        proposal = {"repository": "owner/repo", "tag": "v0.1.0"}
        with patch("bureau.services.git.release_command", return_value=(
            {"release_confirmation": proposal}, 200,
        )) as release:
            response = self.client.post("/api/command", json={
                "command": "/git release", "chat_id": chat_id,
            })
            self.assertEqual(response.status_code, 200, response.json())
            self.assertEqual(response.json()["release_confirmation"], proposal)
            self.assertEqual(release.call_args.args[3:], (None, None, None))
            response = self.client.post("/api/command", json={
                "command": "/git release 0.9.0", "chat_id": chat_id,
                "release_confirmation": proposal,
            })
            self.assertEqual(response.status_code, 200, response.json())
            self.assertEqual(release.call_args.args[3:], ("0.9.0", proposal, None))
            response = self.client.post("/api/command", json={
                "command": "/git release 0.9.0", "chat_id": chat_id,
                "release_confirmation": proposal, "release_revision": "Shorten",
            })
            self.assertEqual(response.status_code, 200, response.json())
            self.assertEqual(release.call_args.args[3:], ("0.9.0", proposal, "Shorten"))
        for version in ("note", "1.2", "1.02.3", "1.2.3-rc1", "1.2.3 extra"):
            with self.subTest(version=version):
                response = self.client.post("/api/command", json={
                    "command": f"/git release {version}", "chat_id": chat_id,
                })
                self.assertEqual(response.status_code, 400, response.json())

    def test_git_release_prompt_requests_english_in_italian_interface(self):
        with self.backend.DATABASE_SCOPE.open():
            prompt = self.backend.build_git_release_prompt(
                "v0.9.0", "v0.8.0", "aggiunge una funzione", self.backend.get_db(),
            )
        self.assertIn("in English", prompt)
        self.assertIn("aggiunge una funzione", prompt)

    def test_git_commit_command_stages_chat_directory_and_commits_locally(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-project"
        repository.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
        subprocess.run(
            ["git", "config", "user.name", "Webchat test"], cwd=repository, check=True
        )
        subprocess.run(
            ["git", "config", "user.email", "webchat-test@example.invalid"],
            cwd=repository, check=True,
        )
        (repository / "tracked.txt").write_text("iniziale\n")
        subprocess.run(["git", "add", "."], cwd=repository, check=True)
        subprocess.run(["git", "commit", "-m", "inizializzazione"], cwd=repository,
                       check=True, capture_output=True, text=True)
        (repository / "tracked.txt").write_text("modificato\n")
        (repository / "nuovo.txt").write_text("nuovo\n")
        branch_before = subprocess.run(
            ["git", "branch", "--show-current"], cwd=repository, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()

        response = self.client.post("/api/command", json={
            "command": "/git commit aggiunta feature", "chat_id": chat_id,
        })
        self.assertEqual(response.status_code, 200, response.json())
        self.assertIn("aggiunta feature", response.json()["reply"])
        commit_message = subprocess.run(
            ["git", "log", "-1", "--format=%s"], cwd=repository, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
        branch_after = subprocess.run(
            ["git", "branch", "--show-current"], cwd=repository, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
        self.assertEqual(commit_message, "aggiunta feature")
        self.assertEqual(branch_after, branch_before)
        self.assertEqual(
            subprocess.run(["git", "status", "--porcelain"], cwd=repository,
                           check=True, capture_output=True, text=True).stdout,
            "",
        )

    def test_git_commit_without_message_generates_one_with_copilot(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-auto-message"
        repository.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
        subprocess.run(
            ["git", "config", "user.name", "Webchat test"], cwd=repository, check=True
        )
        subprocess.run(
            ["git", "config", "user.email", "webchat-test@example.invalid"],
            cwd=repository, check=True,
        )
        (repository / "tracked.txt").write_text("iniziale\n")
        subprocess.run(["git", "add", "."], cwd=repository, check=True)
        subprocess.run(
            ["git", "commit", "-m", "inizializzazione"], cwd=repository,
            check=True, capture_output=True, text=True,
        )
        (repository / "tracked.txt").write_text("modificato\n")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()

        generated_prompts = []
        self.install_git_service(
            generate_commit_message=lambda prompt, db: (
                generated_prompts.append(prompt) or "fix: aggiorna il contenuto"
            )
        )
        response = self.client.post("/api/command", json={
            "command": "/git commit", "chat_id": chat_id,
        })

        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(len(generated_prompts), 1)
        prompt = generated_prompts[0]
        self.assertIn("Diff staged:", prompt)
        self.assertIn("+modificato", prompt)
        proposal = response.json()["commit_confirmation"]
        self.assertEqual(proposal["message"], "fix: aggiorna il contenuto")
        response = self.client.post("/api/command", json={
            "command": "/git commit", "chat_id": chat_id, "commit_confirmation": proposal,
        })
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(len(generated_prompts), 1)
        commit_message = subprocess.run(
            ["git", "log", "-1", "--format=%s"], cwd=repository, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
        self.assertEqual(commit_message, "fix: aggiorna il contenuto")

    def test_git_commit_generation_failure_restores_unstaged_changes(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-auto-message-failure"
        repository.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
        subprocess.run(
            ["git", "config", "user.name", "Webchat test"], cwd=repository, check=True
        )
        subprocess.run(
            ["git", "config", "user.email", "webchat-test@example.invalid"],
            cwd=repository, check=True,
        )
        (repository / "file.txt").write_text("modifica\n")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()

        def fail_commit_message(prompt, db):
            raise RuntimeError("Copilot offline")

        self.install_git_service(generate_commit_message=fail_commit_message)
        response = self.client.post("/api/command", json={
            "command": "/git commit", "chat_id": chat_id,
        })

        self.assertEqual(response.status_code, 503)
        self.assertIn("Copilot offline", response.json()["error"])
        self.assertEqual(
            subprocess.run(
                ["git", "status", "--porcelain"], cwd=repository, check=True,
                capture_output=True, text=True,
            ).stdout,
            "?? file.txt\n",
        )

    def test_git_commit_revision_and_stale_index(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-review-subject"
        repository.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
        (repository / "file.txt").write_text("first\n")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()
        prompts = []
        self.install_git_service(generate_commit_message=lambda prompt, db: (
            prompts.append(prompt) or ("Initial subject" if len(prompts) == 1 else "Revised subject")
        ))
        response = self.client.post("/api/command", json={
            "command": "/git commit", "chat_id": chat_id,
        })
        self.assertEqual(response.status_code, 200, response.json())
        proposal = response.json()["commit_confirmation"]
        response = self.client.post("/api/command", json={
            "command": "/git commit", "chat_id": chat_id,
            "commit_confirmation": proposal, "commit_revision": "Make it shorter",
        })
        self.assertEqual(response.status_code, 200, response.json())
        proposal = response.json()["commit_confirmation"]
        self.assertEqual(proposal["message"], "Revised subject")
        self.assertIn("Make it shorter", prompts[-1])
        self.assertIn("Initial subject", prompts[-1])
        self.assertIn("al massimo 72 caratteri", prompts[-1])
        self.assertGreater(prompts[-1].rindex("72"), prompts[-1].index("Make it shorter"))
        (repository / "file.txt").write_text("second\n")
        subprocess.run(["git", "add", "file.txt"], cwd=repository, check=True)
        for revision in (None, "Revise again"):
            payload = {
                "command": "/git commit", "chat_id": chat_id,
                "commit_confirmation": proposal,
            }
            if revision:
                payload["commit_revision"] = revision
            response = self.client.post("/api/command", json=payload)
            self.assertEqual(response.status_code, 409, response.json())
        self.assertEqual(len(prompts), 2)
        self.assertEqual(subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=repository,
            capture_output=True, text=True,
        ).returncode, 128)

    def test_git_commit_invalid_generated_subject_reports_localized_cause(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-invalid-subject"
        repository.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
        (repository / "file.txt").write_text("change\n")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()
        with patch.object(
            self.backend.DIRECTLINE_SERVICE, "_service_task_module",
        ) as module:
            module.return_value.prompt.return_value = "A" * 73
            response = self.client.post("/api/command", json={
                "command": "/git commit", "chat_id": chat_id,
            })
        self.assertEqual(response.status_code, 503)
        self.assertIn("73 caratteri", response.json()["error"])
        self.assertNotIn("command.autoname.invalidTitle", response.json()["error"])
        self.assertEqual(
            subprocess.run(
                ["git", "status", "--porcelain"], cwd=repository, check=True,
                capture_output=True, text=True,
            ).stdout,
            "?? file.txt\n",
        )
        module.return_value.prompt.assert_called_once()

    def test_git_commit_with_message_commits_existing_staged_changes(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-staged"
        repository.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
        subprocess.run(
            ["git", "config", "user.name", "Webchat test"], cwd=repository, check=True
        )
        subprocess.run(
            ["git", "config", "user.email", "webchat-test@example.invalid"],
            cwd=repository, check=True,
        )
        (repository / "staged.txt").write_text("staged\n")
        subprocess.run(["git", "add", "."], cwd=repository, check=True)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()

        choice = self.client.post("/api/command", json={
            "command": "/git commit commit non autorizzato", "chat_id": chat_id,
        })
        self.assertEqual(choice.status_code, 200, choice.json())
        self.assertTrue(choice.json()["commit_scope_required"])
        self.assertEqual(
            subprocess.run(["git", "status", "--porcelain"], cwd=repository,
                           check=True, capture_output=True, text=True).stdout,
            "A  staged.txt\n",
        )
        response = self.client.post("/api/command", json={
            "command": "/git commit commit non autorizzato",
            "chat_id": chat_id, "commit_scope": "all",
        })
        self.assertEqual(response.status_code, 200, response.json())
        self.assertIn("commit non autorizzato", response.json()["reply"])
        self.assertEqual(
            subprocess.run(["git", "status", "--porcelain"], cwd=repository,
                           check=True, capture_output=True, text=True).stdout,
            "",
        )
        self.assertEqual(self.client.post("/api/command", json={
            "command": "/git commit messaggio", "chat_id": str(uuid.uuid4()),
        }).status_code, 400)
        studio_chat_id = self.insert_chat()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET provider = 'studio' WHERE id = ?", (studio_chat_id,)
            )
            db.commit()
        self.select_chat(studio_chat_id)
        studio_response = self.client.post("/api/command", json={
            "command": "/git commit messaggio", "chat_id": studio_chat_id,
        })
        self.assertEqual(studio_response.status_code, 400)
        self.assertIn("non è disponibile in Copilot Studio", studio_response.json()["error"])

    def test_git_commit_auto_message_uses_staged_changes_only(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-staged-auto-message"
        repository.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
        subprocess.run(
            ["git", "config", "user.name", "Webchat test"], cwd=repository, check=True
        )
        subprocess.run(
            ["git", "config", "user.email", "webchat-test@example.invalid"],
            cwd=repository, check=True,
        )
        staged_file = repository / "staged.txt"
        staged_file.write_text("staged\n")
        subprocess.run(["git", "add", "staged.txt"], cwd=repository, check=True)
        staged_file.write_text("unstaged edit\n")
        (repository / "other.txt").write_text("leave untracked\n")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()

        generated_prompts = []
        self.install_git_service(
            generate_commit_message=lambda prompt, db: (
                generated_prompts.append(prompt) or "Aggiunge file staged"
            )
        )
        choice = self.client.post("/api/command", json={
            "command": "/git commit", "chat_id": chat_id,
        })
        self.assertEqual(choice.status_code, 200, choice.json())
        self.assertTrue(choice.json()["commit_scope_required"])
        response = self.client.post("/api/command", json={
            "command": "/git commit", "chat_id": chat_id,
            "commit_scope": "staged",
        })

        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(len(generated_prompts), 1)
        self.assertIn("+staged", generated_prompts[0])
        self.assertNotIn("unstaged edit", generated_prompts[0])
        response = self.client.post("/api/command", json={
            "command": "/git commit", "chat_id": chat_id,
            "commit_confirmation": response.json()["commit_confirmation"],
        })
        self.assertEqual(response.status_code, 200, response.json())
        committed_file = subprocess.run(
            ["git", "show", "HEAD:staged.txt"], cwd=repository, check=True,
            capture_output=True, text=True,
        ).stdout
        self.assertEqual(committed_file, "staged\n")
        self.assertEqual(
            subprocess.run(
                ["git", "status", "--porcelain"], cwd=repository, check=True,
                capture_output=True, text=True,
            ).stdout,
            " M staged.txt\n?? other.txt\n",
        )

    def test_git_commit_auto_message_summarizes_large_staged_diff(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-large-staged-diff"
        repository.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repository, check=True)
        subprocess.run(
            ["git", "config", "user.name", "Webchat test"], cwd=repository, check=True
        )
        subprocess.run(
            ["git", "config", "user.email", "webchat-test@example.invalid"],
            cwd=repository, check=True,
        )
        (repository / "large.txt").write_text("contenuto di prova\n" * 8000)
        subprocess.run(["git", "add", "."], cwd=repository, check=True)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()

        generated_prompts = []
        self.install_git_service(
            generate_commit_message=lambda prompt, db: (
                generated_prompts.append(prompt) or "Aggiunge contenuto"
            )
        )
        choice = self.client.post("/api/command", json={
            "command": "/git commit", "chat_id": chat_id,
        })
        self.assertTrue(choice.json()["commit_scope_required"])
        response = self.client.post("/api/command", json={
            "command": "/git commit", "chat_id": chat_id,
            "commit_scope": "staged",
        })

        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(len(generated_prompts), 1)
        prompt = generated_prompts[0]
        self.assertLess(len(prompt.encode("utf-8")), 100_000)
        self.assertIn("Riepilogo delle modifiche staged", prompt)
        self.assertIn("large.txt", prompt)
        self.assertIn("[Diff abbreviato per dimensione]", prompt)
        response = self.client.post("/api/command", json={
            "command": "/git commit", "chat_id": chat_id,
            "commit_confirmation": response.json()["commit_confirmation"],
        })
        self.assertEqual(response.status_code, 200, response.json())
        commit_message = subprocess.run(
            ["git", "log", "-1", "--format=%s"], cwd=repository, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
        self.assertEqual(commit_message, "Aggiunge contenuto")

    def test_git_status_shows_branch_and_worktree_changes(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-status"
        repository.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repository, check=True)
        (repository / "untracked.txt").write_text("stato\n")
        (repository / "nuova").mkdir()
        (repository / "nuova" / "file.txt").write_text("stato\n")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()

        response = self.client.post("/api/command", json={
            "command": "/git status", "chat_id": chat_id,
        })
        self.assertEqual(response.status_code, 200, response.json())
        self.assertIn("##", response.json()["reply"])
        self.assertIn("main", response.json()["reply"])
        self.assertIn("?? untracked.txt", response.json()["reply"])
        self.assertIn("?? nuova/file.txt", response.json()["reply"])
        self.assertEqual(
            subprocess.run(["git", "status", "--porcelain"], cwd=repository,
                           check=True, capture_output=True, text=True).stdout,
            "?? nuova/\n?? untracked.txt\n",
        )

    def test_git_push_pushes_current_branch_to_its_upstream(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-push"
        repository.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repository, check=True)
        subprocess.run(
            ["git", "config", "user.name", "Webchat test"], cwd=repository, check=True
        )
        subprocess.run(
            ["git", "config", "user.email", "webchat-test@example.invalid"],
            cwd=repository, check=True,
        )
        (repository / "tracked.txt").write_text("iniziale\n")
        subprocess.run(["git", "add", "."], cwd=repository, check=True)
        subprocess.run(["git", "commit", "-m", "inizializzazione"], cwd=repository,
                       check=True, capture_output=True, text=True)
        remote = self.config_dir / "git-push-remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        subprocess.run(
            ["git", "remote", "add", "origin", str(remote)],
            cwd=repository, check=True,
        )
        subprocess.run(
            ["git", "push", "-u", "origin", "main"], cwd=repository, check=True,
            capture_output=True, text=True,
        )
        (repository / "tracked.txt").write_text("aggiornato\n")
        subprocess.run(["git", "commit", "-am", "aggiornamento"], cwd=repository,
                       check=True, capture_output=True, text=True)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()

        response = self.client.post("/api/command", json={
            "command": "/git push", "chat_id": chat_id,
        })
        self.assertEqual(response.status_code, 200, response.json())
        self.assertIn("main", response.json()["reply"])
        remote_commit = subprocess.run(
            ["git", "--git-dir", str(remote), "rev-parse", "refs/heads/main"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        local_commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repository, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
        self.assertEqual(remote_commit, local_commit)

    def test_git_pull_updates_clean_repository_and_rejects_local_changes(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-pull"
        repository.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repository, check=True)
        for key, value in (
            ("user.name", "Webchat test"), ("user.email", "webchat-test@example.invalid"),
        ):
            subprocess.run(["git", "config", key, value], cwd=repository, check=True)
        (repository / "tracked.txt").write_text("iniziale\n")
        subprocess.run(["git", "add", "."], cwd=repository, check=True)
        subprocess.run(
            ["git", "commit", "-m", "inizializzazione"], cwd=repository, check=True,
            capture_output=True, text=True,
        )
        remote = self.config_dir / "git-pull-remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        subprocess.run(["git", "remote", "add", "origin", str(remote)],
                       cwd=repository, check=True)
        subprocess.run(
            ["git", "push", "-u", "origin", "main"], cwd=repository, check=True,
            capture_output=True, text=True,
        )
        remote_worktree = self.config_dir / "git-pull-remote-worktree"
        subprocess.run(
            ["git", "clone", "-q", "--branch", "main", str(remote), str(remote_worktree)],
            check=True,
        )
        for key, value in (
            ("user.name", "Webchat test"), ("user.email", "webchat-test@example.invalid"),
        ):
            subprocess.run(["git", "config", key, value], cwd=remote_worktree, check=True)
        (remote_worktree / "tracked.txt").write_text("aggiornato dal remoto\n")
        subprocess.run(["git", "commit", "-am", "aggiornamento remoto"],
                       cwd=remote_worktree, check=True, capture_output=True, text=True)
        subprocess.run(["git", "push"], cwd=remote_worktree, check=True,
                       capture_output=True, text=True)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()

        response = self.client.post("/api/command", json={
            "command": "/git pull", "chat_id": chat_id,
        })
        self.assertEqual(response.status_code, 200, response.json())
        self.assertIn("aggiornato dal remoto", (repository / "tracked.txt").read_text())

        (repository / "local.txt").write_text("modifica locale\n")
        rejected = self.client.post("/api/command", json={
            "command": "/git pull", "chat_id": chat_id,
        })
        self.assertEqual(rejected.status_code, 409)
        self.assertIn("modifiche non salvate", rejected.json()["error"])
        invalid = self.client.post("/api/command", json={
            "command": "/git pull --rebase", "chat_id": chat_id,
        })
        self.assertEqual(invalid.status_code, 400)

    def prepare_github_auth_repository(self):
        repository = Path(tempfile.mkdtemp(dir=self.config_dir))
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repository, check=True)
        for key, value in (
            ("user.name", "Webchat test"), ("user.email", "webchat-test@example.invalid"),
        ):
            subprocess.run(["git", "config", key, value], cwd=repository, check=True)
        (repository / "file.txt").write_text("contenuto\n")
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()
        return repository, chat_id

    def test_git_commit_and_push_switch_github_account_and_notify(self):
        run = subprocess.run
        for command, url in (
            ("/git commit prova", "https://github.com/alterbang/repo.git"),
            ("/git push", "git@github.com:alterbang/repo.git"),
            ("/git push", "ssh://git@github.com/alterbang/repo.git"),
            ("/git push", "https://github.com/AlterBang/repo.git"),
        ):
            with self.subTest(command=command, url=url):
                repository, chat_id = self.prepare_github_auth_repository()
                run(["git", "remote", "add", "origin", url], cwd=repository, check=True)
                calls = []

                def execute(arguments, **kwargs):
                    if arguments[0] == "gh" or arguments[:2] in (
                        ["git", "push"], ["git", "commit"],
                    ):
                        self.assertTrue(self.backend.GIT_SERVICE.github_auth_lock.locked())
                        calls.append(arguments)
                    if arguments[0] == "gh":
                        return subprocess.CompletedProcess(arguments, 0, "", "")
                    if arguments[:2] == ["git", "push"]:
                        return subprocess.CompletedProcess(arguments, 0, "Push completato", "")
                    return run(arguments, **kwargs)

                self.install_git_service(
                    run_process=execute,
                    environment=self.git_environment(),
                )
                response = self.client.post("/api/command", json={
                    "command": command, "chat_id": chat_id,
                })
                self.assertEqual(response.status_code, 200, response.json())
                expected_owner = "AlterBang" if "/AlterBang/" in url else "alterbang"
                self.assertEqual(calls[0], [
                    "gh", "auth", "switch", "--hostname", "github.com", "--user", expected_owner,
                ])
                self.assertEqual(calls[1][:2], ["git", command.split()[1]])
                self.assertIn(expected_owner, response.json()["notice"])
                self.assertIn("gh auth switch", response.json()["notice"])
                self.assertEqual(
                    run(["git", "config", "user.email"], cwd=repository,
                        capture_output=True, text=True, check=True).stdout.strip(),
                    "webchat-test@example.invalid",
                )

    def test_github_account_follows_push_remote_and_rewritten_push_url(self):
        repository, _ = self.prepare_github_auth_repository()
        run = subprocess.run
        for name in ("origin", "upstream", "preferred", "push-target"):
            run(["git", "remote", "add", name, "https://github.com/wrong/repo.git"],
                cwd=repository, check=True)
        for key, value in (
            ("branch.main.remote", "upstream"),
            ("remote.pushDefault", "preferred"),
            ("branch.main.pushRemote", "push-target"),
            ("remote.push-target.pushurl", "account:repo.git"),
            ("url.https://github.com/alterbang/.insteadOf", "account:"),
        ):
            run(["git", "config", key, value], cwd=repository, check=True)
        calls = []

        def execute(arguments, **kwargs):
            if arguments[0] == "gh":
                calls.append(arguments)
                return subprocess.CompletedProcess(arguments, 0, "", "")
            return run(arguments, **kwargs)

        service = self.install_git_service(
            run_process=execute,
            environment=self.git_environment(),
        )
        notice = service.switch_repository_github_account(repository)
        self.assertEqual(calls[0][-1], "alterbang")
        self.assertEqual(notice["parameters"]["remote"], "push-target")

    def test_git_auth_failure_blocks_commit_and_push_and_reports_later_failure(self):
        run = subprocess.run
        for command, switch_result, git_result, expected_status in (
            ("/git commit prova", 1, 0, 409),
            ("/git push", 1, 0, 409),
            ("/git push", 0, 1, 502),
            ("/git commit prova", 0, 1, 500),
        ):
            with self.subTest(command=command, switch_result=switch_result):
                repository, chat_id = self.prepare_github_auth_repository()
                run(["git", "remote", "add", "origin", "https://github.com/alterbang/repo.git"],
                    cwd=repository, check=True)
                git_calls = []

                def execute(arguments, **kwargs):
                    if arguments[0] == "gh":
                        return subprocess.CompletedProcess(arguments, switch_result, "", "")
                    if arguments[:2] in (["git", "push"], ["git", "commit"]):
                        git_calls.append(arguments)
                        return subprocess.CompletedProcess(arguments, git_result, "", "errore Git")
                    return run(arguments, **kwargs)

                self.install_git_service(
                    run_process=execute,
                    environment=self.git_environment(),
                )
                response = self.client.post("/api/command", json={
                    "command": command, "chat_id": chat_id,
                })
                self.assertEqual(response.status_code, expected_status, response.json())
                self.assertIn("alterbang", response.json()["error"])
                self.assertEqual(len(git_calls), int(switch_result == 0))
                if switch_result == 0:
                    self.assertIn("Account GitHub selezionato", response.json()["error"])
                elif command.startswith("/git commit"):
                    self.assertIn("rimaste staged", response.json()["error"])

    def test_git_auth_rejects_environment_tokens_and_ambiguous_github_owners(self):
        repository, chat_id = self.prepare_github_auth_repository()
        run = subprocess.run

        def execute(arguments, **kwargs):
            self.assertNotEqual(arguments[0], "gh")
            self.assertNotEqual(arguments[:2], ["git", "push"])
            return run(arguments, **kwargs)

        subprocess.run(
            ["git", "remote", "add", "origin", "https://github.com/alterbang/repo.git"],
            cwd=repository, check=True,
        )
        self.install_git_service(
            run_process=execute,
            environment=self.git_environment(GH_TOKEN="token-di-test"),
        )
        response = self.client.post("/api/command", json={
            "command": "/git push", "chat_id": chat_id,
        })
        self.assertEqual(response.status_code, 409, response.json())
        self.assertIn("GH_TOKEN", response.json()["error"])
        self.assertNotIn("token-di-test", response.json()["error"])
        for owner in ("alterbang", "another-user"):
            subprocess.run(
                ["git", "config", "--add", "remote.origin.pushurl",
                 f"git@github.com:{owner}/repo.git"], cwd=repository, check=True,
            )
        self.install_git_service(
            run_process=execute,
            environment=self.git_environment(),
        )
        response = self.client.post("/api/command", json={
            "command": "/git push", "chat_id": chat_id,
        })
        self.assertEqual(response.status_code, 409, response.json())
        self.assertIn("account diversi", response.json()["error"])

    def test_git_auth_messages_follow_language_and_preserve_git_output(self):
        repository, chat_id = self.prepare_github_auth_repository()
        subprocess.run(
            ["git", "remote", "add", "origin", "https://github.com/alterbang/repo.git"],
            cwd=repository, check=True,
        )
        self.client.put("/api/language", json={"language": "en"})
        self.install_git_service(environment=self.git_environment(GH_TOKEN="test"))
        blocked = self.client.post("/api/command", json={
            "command": "/git push", "chat_id": chat_id,
        })
        self.assertEqual(blocked.status_code, 409)
        self.assertIn("overrides the gh account", blocked.json()["error"])

        def execute(arguments, **kwargs):
            if arguments[0] == "gh":
                return subprocess.CompletedProcess(arguments, 0, "", "")
            if arguments[:2] == ["git", "push"]:
                return subprocess.CompletedProcess(arguments, 1, "", "errore Git esterno")
            return subprocess.run(arguments, **kwargs)

        self.install_git_service(
            run_process=execute, environment=self.git_environment(),
        )
        failed = self.client.post("/api/command", json={
            "command": "/git push", "chat_id": chat_id,
        })
        self.assertEqual(failed.status_code, 502)
        self.assertIn("GitHub account selected", failed.json()["error"])
        self.assertIn("errore Git esterno", failed.json()["error"])

    def test_github_default_user_settings_validate_and_persist(self):
        url = "/api/github/settings"
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.get(url).status_code, 401)
        self.assertEqual(anonymous.put(url, json={"default_user": "test"}).status_code, 401)
        self.assertEqual(self.client.get(url).json()["default_user"], "")
        self.assertEqual(self.client.put(url, json={"default_user": " Paolo-Test "}).status_code, 200)
        self.assertEqual(self.client.get(url).json()["default_user"], "Paolo-Test")
        for value in (None, 42, "-bad", "bad-", "a" * 40, "bad/name"):
            self.assertEqual(self.client.put(url, json={"default_user": value}).status_code, 400)
        self.assertEqual(self.client.get(url).json()["default_user"], "Paolo-Test")
        self.assertEqual(self.client.put(url, json={"default_user": ""}).status_code, 200)
        self.assertEqual(self.client.get(url).json()["default_user"], "")

    def test_github_default_user_only_used_for_missing_owner(self):
        run = subprocess.run
        for command, owner_result, fallback_result, configured, expected_status, expected_users in (
            ("/git push", "missing", 0, "personale", 200, ["organizzazione", "personale"]),
            ("/git commit prova", "missing", 0, "personale", 200, ["organizzazione", "personale"]),
            ("/git push", "ok", 0, "personale", 200, ["organizzazione"]),
            ("/git push", "missing", 1, "personale", 409, ["organizzazione", "personale"]),
            ("/git push", "missing", 0, "", 409, ["organizzazione"]),
            ("/git push", "error", 0, "personale", 409, ["organizzazione"]),
        ):
            with self.subTest(command=command, owner_result=owner_result, fallback_result=fallback_result,
                              configured=configured):
                repository, chat_id = self.prepare_github_auth_repository()
                run(["git", "remote", "add", "origin",
                     "https://github.com/organizzazione/repo.git"], cwd=repository, check=True)
                self.client.put("/api/github/settings", json={"default_user": configured})
                users = []
                git_calls = []

                def execute(arguments, **kwargs):
                    if arguments[0] == "gh":
                        user = arguments[-1]
                        users.append(user)
                        if user == "organizzazione":
                            if owner_result == "missing":
                                return subprocess.CompletedProcess(
                                    arguments, 1, "",
                                    "not logged in to github.com account organizzazione\n",
                                )
                            if owner_result == "error":
                                return subprocess.CompletedProcess(arguments, 1, "", "config error")
                            return subprocess.CompletedProcess(arguments, 0, "", "")
                        return subprocess.CompletedProcess(arguments, fallback_result, "", "")
                    if arguments[:2] == ["git", "push"]:
                        git_calls.append(arguments)
                        return subprocess.CompletedProcess(arguments, 0, "Push completato", "")
                    if arguments[:2] == ["git", "commit"]:
                        git_calls.append(arguments)
                        return run(arguments, **kwargs)
                    return run(arguments, **kwargs)

                self.install_git_service(
                    run_process=execute,
                    environment=self.git_environment(),
                )
                response = self.client.post("/api/command", json={
                    "command": command, "chat_id": chat_id,
                })
                self.assertEqual(response.status_code, expected_status, response.json())
                self.assertEqual(users, expected_users)
                self.assertEqual(len(git_calls), int(expected_status == 200))
                if owner_result == "missing" and expected_status == 200:
                    self.assertIn("personale", response.json()["notice"])
                    self.assertIn("organizzazione", response.json()["notice"])
                if owner_result == "missing" and configured and fallback_result:
                    self.assertIn("personale", response.json()["error"])

    @unittest.skipUnless(shutil.which("gh"), "GitHub CLI non installata")
    def test_github_default_switch_with_isolated_gh_configuration(self):
        repository, chat_id = self.prepare_github_auth_repository()
        subprocess.run(
            ["git", "remote", "add", "origin", "https://github.com/organizzazione/repo.git"],
            cwd=repository, check=True,
        )
        config = Path(tempfile.mkdtemp(dir=self.config_dir))
        (config / "hosts.yml").write_text(
            "github.com:\n"
            "    user: altro\n"
            "    oauth_token: fake-altro\n"
            "    users:\n"
            "        altro:\n"
            "            oauth_token: fake-altro\n"
            "        personale:\n"
            "            oauth_token: fake-personale\n"
        )
        self.client.put("/api/github/settings", json={"default_user": "personale"})
        self.install_git_service(
            environment=self.git_environment(GH_CONFIG_DIR=str(config)),
        )
        response = self.client.post("/api/command", json={
            "command": "/git commit prova", "chat_id": chat_id,
        })
        self.assertEqual(response.status_code, 200, response.json())
        self.assertIn("personale", response.json()["notice"])
        self.assertIn("organizzazione", response.json()["notice"])
        self.assertIn("user: personale", (config / "hosts.yml").read_text())

    def test_git_branch_create_switch_and_safe_delete(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-branches"
        repository.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repository, check=True)
        subprocess.run(
            ["git", "config", "user.name", "Webchat test"], cwd=repository, check=True
        )
        subprocess.run(
            ["git", "config", "user.email", "webchat-test@example.invalid"],
            cwd=repository, check=True,
        )
        (repository / "tracked.txt").write_text("base\n")
        nested_cwd = repository / "src" / "feature"
        nested_cwd.mkdir(parents=True)
        subprocess.run(["git", "add", "."], cwd=repository, check=True)
        subprocess.run(["git", "commit", "-m", "base"], cwd=repository, check=True,
                       capture_output=True, text=True)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(nested_cwd), chat_id),
            )
            db.commit()

        def git_command(command):
            return self.client.post("/api/command", json={
                "command": command, "chat_id": chat_id,
            })

        current = git_command("/git branch")
        self.assertEqual(current.status_code, 200)
        self.assertEqual(current.json()["branch"], "main")
        self.assertFalse(current.json()["dirty"])
        self.assertEqual(current.json()["cwd_name"], "feature")
        (repository / "untracked.txt").write_text("non committato\n")
        dirty = git_command("/git branch")
        self.assertEqual(dirty.status_code, 200, dirty.json())
        self.assertTrue(dirty.json()["dirty"])
        (repository / "untracked.txt").unlink()

        created = git_command("/git branch create feature/ui")
        self.assertEqual(created.status_code, 200, created.json())
        self.assertEqual(created.json()["branch"], "main")
        self.assertEqual(created.json()["cwd_name"], "feature")
        self.assertEqual(
            subprocess.run(["git", "branch", "--show-current"], cwd=repository,
                           check=True, capture_output=True, text=True).stdout.strip(),
            "main",
        )
        switched = git_command("/git branch switch feature/ui")
        self.assertEqual(switched.status_code, 200, switched.json())
        self.assertEqual(switched.json()["branch"], "feature/ui")
        self.assertEqual(switched.json()["cwd_name"], "feature")
        back_to_main = git_command("/git branch switch main")
        self.assertEqual(back_to_main.status_code, 200, back_to_main.json())
        deleted = git_command("/git branch delete feature/ui")
        self.assertEqual(deleted.status_code, 200, deleted.json())
        self.assertEqual(deleted.json()["branch"], "main")
        self.assertEqual(
            subprocess.run(
                ["git", "show-ref", "--verify", "--quiet", "refs/heads/feature/ui"],
                cwd=repository,
            ).returncode,
            1,
        )
        self.assertEqual(git_command("/git branch create invalid..name").status_code, 400)
        self.assertEqual(git_command("/git branch delete main").status_code, 409)

    def test_git_branch_switch_and_delete_require_clean_idle_repository(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        repository = self.config_dir / "git-branch-guards"
        repository.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repository, check=True)
        subprocess.run(
            ["git", "config", "user.name", "Webchat test"], cwd=repository, check=True
        )
        subprocess.run(
            ["git", "config", "user.email", "webchat-test@example.invalid"],
            cwd=repository, check=True,
        )
        (repository / "tracked.txt").write_text("base\n")
        subprocess.run(["git", "add", "."], cwd=repository, check=True)
        subprocess.run(["git", "commit", "-m", "base"], cwd=repository, check=True,
                       capture_output=True, text=True)
        subprocess.run(["git", "branch", "feature"], cwd=repository, check=True)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), chat_id),
            )
            db.commit()

        def git_command(command):
            return self.client.post("/api/command", json={
                "command": command, "chat_id": chat_id,
            })

        (repository / "untracked.txt").write_text("non salvato\n")
        dirty = git_command("/git branch switch feature")
        self.assertEqual(dirty.status_code, 409)
        self.assertIn("modifiche non salvate", dirty.json()["error"])
        (repository / "untracked.txt").unlink()

        other_chat_id = self.insert_chat()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(repository), other_chat_id),
            )
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid) "
                "VALUES (?, ?, 'running', ?)",
                (str(uuid.uuid4()), other_chat_id, os.getpid()),
            )
            db.commit()
        busy = git_command("/git branch switch feature")
        self.assertEqual(busy.status_code, 409)
        self.assertIn("Copilot sta lavorando", busy.json()["error"])
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("DELETE FROM chat_jobs")
            db.commit()

        self.assertEqual(git_command("/git branch switch feature").status_code, 200)
        (repository / "feature-only.txt").write_text("commit non integrato\n")
        subprocess.run(["git", "add", "."], cwd=repository, check=True)
        subprocess.run(["git", "commit", "-m", "feature"], cwd=repository, check=True,
                       capture_output=True, text=True)
        sessions = self.backend.SESSION_STATE_DIR
        sessions.rename(self.config_dir / "moved-sessions")
        sessions.write_text("not a directory")
        unreadable = git_command("/git branch switch main")
        self.assertEqual(unreadable.status_code, 503)
        self.assertIn("GitHub Copilot", unreadable.json()["error"])
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("UPDATE chats SET provider = 'claude' WHERE id = ?", (chat_id,))
            db.commit()
        other_provider = git_command("/git branch switch main")
        self.assertEqual(other_provider.status_code, 200, other_provider.json())
        self.assertEqual(git_command("/git branch switch feature").status_code, 200)
        sessions.unlink()
        external = sessions / str(uuid.uuid4())
        external.mkdir(parents=True)
        (external / "workspace.yaml").write_text(f"cwd: {repository}\n")
        (external / f"inuse.{os.getpid()}.lock").touch()
        external_session = git_command("/git branch switch main")
        self.assertEqual(external_session.status_code, 409)
        self.assertIn("GitHub Copilot sta lavorando", external_session.json()["error"])
        shutil.rmtree(sessions)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("UPDATE chats SET provider = 'copilot' WHERE id = ?", (chat_id,))
            db.commit()
        without_copilot = git_command("/git branch switch main")
        self.assertEqual(without_copilot.status_code, 200, without_copilot.json())
        unmerged = git_command("/git branch delete feature")
        self.assertEqual(unmerged.status_code, 409)
        self.assertIn("not fully merged", unmerged.json()["error"])

    def test_copy_copilot_keeps_history_settings_and_auto_provenance(self):
        chat_id = self.insert_chat()
        source = self.backend.SESSION_STATE_DIR / chat_id
        source.mkdir()
        (source / "workspace.yaml").write_text(
            f"name: Chat originale\ncwd: {self.config_dir}\n",
        )
        history = "".join(json.dumps({
            "type": role, "timestamp": "2026-01-01T00:00:00Z",
            "data": {"content": text},
        }) + "\n" for role, text in (
            ("user.message", "Contesto originale"), ("assistant.message", "Risposta"),
        ))
        (source / "events.jsonl").write_text(history)
        target = self.backend.SESSION_STATE_DIR / "cartella con spazi"
        target.mkdir()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ?, model = 'auto', "
                "auto_tier = 'hydrafusion', mode = 'agent', permissions = '[\"all\"]', "
                "pending_plan = '1', mcp_servers = '[\"server\"]' WHERE id = ?",
                (str(self.config_dir), chat_id),
            )
            self.backend.mark_auto_model_response(db, chat_id, "2026-01-01T00:00:00Z")
            db.commit()
        copied_id = str(uuid.uuid4())

        async def fork(source_id, directory, title):
            self.assertEqual((source_id, directory, title),
                             (chat_id, str(target), "Chat originale"))
            copied = self.backend.SESSION_STATE_DIR / copied_id
            copied.mkdir()
            (copied / "events.jsonl").write_text(history)
            (copied / "workspace.yaml").write_text(f"name: {title}\ncwd: {directory}\n")
            return copied_id

        with patch.object(self.backend.sdk_manager, "fork_session", new=AsyncMock(
            side_effect=fork,
        )):
            response = self.client.post(f"/api/chats/{chat_id}/copy", json={"cwd": str(target)})
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["chat_id"], copied_id)
        copied_history = self.client.get(f"/api/chats/{copied_id}")
        self.assertEqual(copied_history.status_code, 200)
        self.assertTrue(copied_history.json()[-1]["auto_model"])
        self.assertEqual((source / "events.jsonl").read_text(), history)
        with self.backend.DATABASE_SCOPE.open():
            row = self.backend.get_db().execute(
                "SELECT provider, working_directory, model, auto_tier, mode, permissions, "
                "pending_plan, mcp_servers FROM chats WHERE id = ?", (copied_id,),
            ).fetchone()
        self.assertEqual(tuple(row), (
            "copilot", str(target), "auto", "hydrafusion", "agent", '["all"]', "1",
            '["server"]',
        ))

    def test_copy_copilot_in_current_directory_sets_explicit_distinct_title(self):
        chat_id = self.insert_chat()
        directory = str(self.config_dir.resolve())
        for original_title in ("Chat originale", "T" * 120):
            with self.subTest(title=original_title):
                fork = AsyncMock(return_value=str(uuid.uuid4()))
                with patch.object(self.backend, "read_native_chat",
                                  return_value={"title": original_title}), \
                        patch.object(self.backend, "chat_working_directory",
                                     return_value=directory), \
                        patch.object(self.backend.sdk_manager, "fork_session", new=fork):
                    response = self.client.post(
                        f"/api/chats/{chat_id}/copy", json={"cwd": "."},
                    )
                self.assertEqual(response.status_code, 200, response.json())
                expected_title = f"Copia: {original_title}"[:120]
                self.assertEqual(response.json()["title"], expected_title)
                self.assertEqual(response.json()["cwd"], directory)
                fork.assert_awaited_once_with(chat_id, directory, expected_title)
                with self.backend.DATABASE_SCOPE.open():
                    copied = self.backend.get_db().execute(
                        "SELECT title FROM chats WHERE id = ?", (response.json()["chat_id"],),
                    ).fetchone()
                self.assertEqual(copied["title"], expected_title)

    def test_copy_copilot_rejects_invalid_busy_and_unavailable_sessions(self):
        chat_id = self.insert_chat()
        endpoint = f"/api/chats/{chat_id}/copy"
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.post(endpoint, json={"cwd": "/tmp"}).status_code, 401)
        self.assertEqual(self.client.post(endpoint, json={"cwd": ""}).status_code, 400)
        self.assertEqual(self.client.post(endpoint, json={"cwd": "/tmp"}).status_code, 404)
        with patch.object(self.backend, "read_native_chat", return_value={"title": "Copia"}), \
                patch.object(self.backend.sdk_manager, "fork_session", new=AsyncMock(
                    side_effect=RuntimeError("fork non supportato"),
                )):
            self.assertEqual(self.client.post(
                endpoint, json={"cwd": str(self.config_dir / "assente")},
            ).status_code, 400)
            response = self.client.post(endpoint, json={"cwd": str(self.config_dir)})
            self.assertEqual(response.status_code, 503)
        self.backend.sdk_manager.active.add(chat_id)
        try:
            response = self.client.post(endpoint, json={"cwd": str(self.config_dir)})
            self.assertEqual(response.status_code, 409)
        finally:
            self.backend.sdk_manager.active.discard(chat_id)
        with self.backend.DATABASE_SCOPE.open():
            count = self.backend.get_db().execute("SELECT COUNT(*) FROM chats").fetchone()[0]
        self.assertEqual(count, 1)

    def test_chat_transfer_requires_bearer_token_and_imports_only_native_transcript(self):
        token = "transfer-secret-" + "x" * 48
        chat_id = str(uuid.uuid4())
        directory = self.config_dir / "bureau@sender"
        transcript = (json.dumps({
            "type": "user.message",
            "timestamp": "2026-01-01T10:00:00.000Z",
            "data": {"content": "Ciao"},
        }) + "\n").encode()
        payload = {
            "version": 3,
            "provider": "cli",
            "chat_id": chat_id,
            "title": "Chat trasferita",
            "source_host": "sender",
        }
        body = gzip.compress(transcript)
        metadata = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
        headers = {"Authorization": f"Bearer {token}", "X-Bureau-Transfer-Metadata": metadata}
        recipient = isolated_env.test_client(self.backend)
        def current_revision():
            return self.backend.snapshot_running_jobs()["chat_revision"]

        self.assertEqual(current_revision(), "")
        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", token), \
                patch.object(self.backend.JOB_EVENT_HUB, "publish_threadsafe") as publish:
            self.assertEqual(recipient.post("/api/chat-transfers", content=body).status_code, 401)
            rejected = recipient.post(
                "https://bureau.example/api/chat-transfers", content=body,
                headers={"Authorization": f"Bearer {'z' * len(token)}"},
            )
            self.assertEqual(rejected.status_code, 401)
            insecure = self.client.post(
                "http://bureau.example/api/chat-transfers", content=body,
                headers={**headers, "Content-Type": "application/gzip",
                         "Cookie": f"session={self.client.cookies['session']}"},
            )
            self.assertEqual(insecure.status_code, 426)
            self.assertEqual(current_revision(), "")
            publish.assert_not_called()
            response = recipient.post(
                "https://bureau.example/api/chat-transfers", content=body, headers={**headers, "Content-Type": "application/gzip"},
            )
            self.assertEqual(response.status_code, 201, response.json())
            revision = current_revision()
            self.assertTrue(revision)
            publish.assert_called_once_with("chats", {"revision": revision})
            listed = self.client.get("/api/chats")
            self.assertEqual(listed.status_code, 200)
            self.assertIn(chat_id, [chat["id"] for chat in listed.json()])
            session_dir = self.backend.SESSION_STATE_DIR / chat_id
            self.assertEqual((session_dir / "events.jsonl").read_bytes(), transcript)
            workspace = self.backend.read_session_metadata(session_dir)
            self.assertEqual(workspace["id"], chat_id)
            self.assertEqual(workspace["user_named"], "true")
            self.assertEqual(workspace["cwd"], str(directory))
            self.assertTrue(workspace["created_at"])
            self.assertTrue(workspace["updated_at"])
            self.assertNotIn(
                r"\ud83d",
                (session_dir / "workspace.yaml").read_text(encoding="utf-8").lower(),
            )
            self.assertEqual(
                self.backend.read_native_chat(chat_id, include_messages=False)["cwd"],
                str(directory),
            )
            self.assertFalse((session_dir / "files").exists())
            duplicate = recipient.post(
                "https://bureau.example/api/chat-transfers", content=body, headers={**headers, "Content-Type": "application/gzip"},
            )
            self.assertEqual(duplicate.status_code, 409)
            self.assertEqual(current_revision(), revision)

            incomplete_id = str(uuid.uuid4())
            incomplete_metadata = base64.urlsafe_b64encode(json.dumps({
                **payload, "chat_id": incomplete_id,
            }).encode()).decode()
            with self.assertLogs(self.backend.LOGGER, level="ERROR"), \
                    patch.object(self.backend.Path, "write_text",
                                 side_effect=OSError("scrittura non riuscita")):
                failed = recipient.post(
                    "https://bureau.example/api/chat-transfers", content=body,
                    headers={**{**headers, "X-Bureau-Transfer-Metadata": incomplete_metadata}, "Content-Type": "application/gzip"},
                )
            self.assertEqual(failed.status_code, 503)
            self.assertFalse((self.backend.SESSION_STATE_DIR / incomplete_id).exists())
            self.assertEqual(current_revision(), revision)
            publish.assert_called_once()
            received_again = recipient.post(
                "https://bureau.example/api/chat-transfers", content=body,
                headers={**{**headers, "X-Bureau-Transfer-Metadata": incomplete_metadata}, "Content-Type": "application/gzip"},
            )
            self.assertEqual(received_again.status_code, 201)
            self.assertNotEqual(current_revision(), revision)
            publish.assert_called_with("chats", {"revision": current_revision()})
        with self.backend.DATABASE_SCOPE.open():
            imported = self.backend.get_db().execute(
                "SELECT provider, working_directory, mode FROM chats WHERE id = ?",
                (chat_id,),
            ).fetchone()
        self.assertEqual(tuple(imported), ("copilot", str(directory), "agent"))

    def test_directline_settings_use_the_configured_service_for_secret_storage(self):
        secret = "directline-secret-for-test"
        response = self.client.post(
            "https://bureau.example/api/directline/settings",
            json={"secret": secret},
        )
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json(), {"ok": True, "configured": True})
        secret_file = self.backend.DIRECTLINE_SERVICE.secret_file
        key_file = self.backend.DIRECTLINE_SERVICE.secret_store.key_file
        self.assertTrue(secret_file.is_file())
        self.assertNotIn(secret.encode(), secret_file.read_bytes())
        from cryptography.fernet import Fernet
        self.assertEqual(
            Fernet(key_file.read_bytes()).decrypt(secret_file.read_bytes()).decode(),
            secret,
        )
        self.assertEqual(
            self.client.get("/api/directline/settings").json(),
            {"configured": True},
        )
        removed = self.client.delete(
            "https://bureau.example/api/directline/settings",
        )
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(removed.json(), {"ok": True, "configured": False})
        self.assertFalse(secret_file.exists())

    def test_autoname_route_uses_the_directline_service_and_studio_adapter(self):
        chat_id = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, provider) "
                "VALUES (?, 'Da rinominare', '2026-01-01T00:00:00+00:00', 'studio')",
                (chat_id,),
            )
            db.execute(
                "INSERT INTO studio_messages (chat_id, role, content, ts) "
                "VALUES (?, 'user', 'Una conversazione di prova', "
                "'2026-01-01T00:00:00+00:00')",
                (chat_id,),
            )
            db.commit()
        self.select_chat(chat_id)
        with patch.object(
            self.backend.DIRECTLINE_SERVICE, "prompt",
            return_value="  # Titolo automatico  ",
        ) as prompt:
            response = self.client.post(
                "/api/command", json={"command": "/autoname", "chat_id": chat_id},
            )
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["title"], "Titolo automatico")
        prompt.assert_called_once()
        with self.backend.DATABASE_SCOPE.open():
            title = self.backend.get_db().execute(
                "SELECT title FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()["title"]
        self.assertEqual(title, "Titolo automatico")

    def test_chat_transfer_connection_test_checks_bearer_and_https(self):
        token = "t" * 64
        receiver = isolated_env.test_client(self.backend)
        endpoint = "/api/chat-transfers/test"
        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", token):
            self.assertEqual(receiver.post("https://bureau.example" + endpoint).status_code, 401)
            self.assertEqual(receiver.post("http://bureau.example" + endpoint, headers={
                "Authorization": f"Bearer {token}",
            }).status_code, 401)
            response = receiver.post("https://bureau.example" + endpoint, headers={
                "Authorization": f"Bearer {token}",
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"protocol": 3})
            self.assertEqual(response.headers["Cache-Control"], "private, no-store")

    def test_chat_transfer_connection_test_reports_diagnostic_results(self):
        token = "t" * 64
        endpoint = "/api/chat-transfer/test"
        headers = {"X-Bureau-Request": "1"}
        remote = isolated_env.test_client(self.backend)
        urls = []

        class LocalOpener:
            def open(inner_self, request, timeout):
                self.assertEqual(timeout, 10)
                urls.append(request.full_url)
                response = remote.post(
                    "https://bureau.example/api/chat-transfers/test", headers=dict(request.header_items()),
                )
                self.assertEqual(response.status_code, 200)
                result = io.BytesIO(response.content)
                result.status = response.status_code
                return result

        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", token), \
                patch.object(
                    self.backend.CHAT_TRANSFER_SERVICE, "connection_opener",
                    return_value=LocalOpener(),
                ):
            self.assertEqual(self.client.post(
                endpoint, json={"host": "bureau.example"},
                headers={"X-Bureau-Request": ""},
            ).status_code, 403)
            self.assertEqual(self.client.post(endpoint, headers=headers, json={"host": "host/path"}).status_code, 400)
            self.assertEqual(self.client.post(endpoint, headers=headers, json={"host": "bureau.example"}).json(), {"ok": True})
            self.assertEqual(self.client.post(endpoint, headers=headers, json={
                "host": "2001:db8::1", "port": "8443",
            }).json(), {"ok": True})
        self.assertEqual(urls, [
            "https://bureau.example:7891/api/chat-transfers/test",
            "https://[2001:db8::1]:8443/api/chat-transfers/test",
        ])

        for url in (endpoint, f"/api/chats/{uuid.uuid4()}/send"):
            for value in ("7891/other", 0, 65536, 8443.5, True, None):
                with self.subTest(url=url, value=value):
                    response = self.client.post(url, headers=headers, json={
                        "host": "bureau.example", "port": value,
                    })
                    self.assertEqual(response.status_code, 400)
                    self.assertIn("Porta HTTPS del destinatario non valida", response.json()["error"])

        errors = (
            (urllib.error.HTTPError("https://x", 401, "", {}, None), "verifica il token"),
            (urllib.error.HTTPError("https://x", 404, "", {}, None), "aggiorna"),
            (urllib.error.URLError("errore rete"), "non raggiungibile"),
        )
        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", token):
            for error, expected in errors:
                with self.subTest(expected=expected), patch.object(
                    self.backend.CHAT_TRANSFER_SERVICE, "connection_opener",
                ) as opener:
                    opener.return_value.open.side_effect = error
                    response = self.client.post(endpoint, headers=headers, json={"host": "bureau.example"})
                    self.assertGreaterEqual(response.status_code, 400)
                    self.assertIn(expected, response.json()["error"])
        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", ""):
            self.assertEqual(self.client.post(endpoint, headers=headers, json={"host": "bureau.example"}).status_code, 503)

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL non disponibile")
    def test_chat_transfer_accepts_self_signed_certificate_for_test_and_send(self):
        token = "t" * 64
        chat_id = str(uuid.uuid4())
        transcript = b'{"type":"user.message"}\n'
        requests = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append((self.path, self.headers.get("Authorization")))
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                body = json.dumps(
                    {"protocol": 3} if self.path == "/api/chat-transfers/test"
                    else {"chat_id": chat_id}
                ).encode()
                self.send_response(200 if self.path == "/api/chat-transfers/test" else 201)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        with tempfile.TemporaryDirectory(dir=self.config_dir) as root:
            cert, key = Path(root) / "cert.pem", Path(root) / "key.pem"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                 "-keyout", str(key), "-out", str(cert), "-days", "1",
                 "-subj", "/CN=untrusted.example"],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert, key)
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", token):
                    response = self.client.post(
                        "/api/chat-transfer/test", headers={"X-Bureau-Request": "1"},
                        json={"host": "127.0.0.1", "port": server.server_port},
                    )
                    self.assertEqual(response.status_code, 200, response.json())
                    result = self.backend.send_chat_transfer_request(
                        "127.0.0.1", {"chat_id": chat_id}, transcript,
                        port=server.server_port,
                    )
                    self.assertEqual(result["chat_id"], chat_id)
                    with self.assertRaises(urllib.error.URLError):
                        urllib.request.urlopen(
                            f"https://127.0.0.1:{server.server_port}/",
                            context=ssl.create_default_context(), timeout=10,
                        )
                self.assertEqual(requests, [
                    ("/api/chat-transfers/test", f"Bearer {token}"),
                    ("/api/chat-transfers", f"Bearer {token}"),
                ])
            finally:
                server.shutdown()
                thread.join()
                server.server_close()

    def test_chat_transfer_routes_by_validated_source_host(self):
        token = "t" * 64
        payload = {
            "version": 3, "provider": "cli", "chat_id": str(uuid.uuid4()),
            "title": "Chat", "source_host": "Sender",
        }
        recipient = isolated_env.test_client(self.backend)

        def post(data):
            metadata = base64.urlsafe_b64encode(json.dumps(data).encode()).decode()
            return recipient.post(
                "https://bureau.example/api/chat-transfers", content=gzip.compress(b'{"type":"user.message"}\n'),
                headers={**{"Authorization": f"Bearer {token}",
                         "X-Bureau-Transfer-Metadata": metadata}, "Content-Type": "application/gzip"},
            )

        with tempfile.TemporaryDirectory(dir=self.config_dir) as root:
            service = self.configure_chat_transfer_service(replace(
                self.backend.CONFIG, config_dir=Path(root), chat_transfer_token=token,
                session_state_dir=self.backend.CONFIG.session_state_dir,
            ))
            with patch.object(service, "receive_transfer") as receive:
                self.assertEqual(post(payload).status_code, 201)
                self.assertEqual(receive.call_args.args[4], Path(root) / "bureau@sender")
                self.assertTrue((Path(root) / "bureau@sender").is_dir())
                self.assertEqual(post({**payload, "source_host": "other-host"}).status_code, 201)
                self.assertEqual(receive.call_args.args[4], Path(root) / "bureau@other-host")
                for invalid in ("../escape", "host/name", "host:42", "[::1]", "", "a" * 249):
                    with self.subTest(host=invalid):
                        self.assertEqual(post({**payload, "source_host": invalid}).status_code, 400)
                self.assertEqual(post({**payload, "version": 2}).status_code, 409)
                self.assertEqual(receive.call_count, 2)

                with patch.object(service, "provider_supports", return_value=False):
                    self.assertEqual(post(payload).status_code, 409)
                self.assertEqual(receive.call_count, 2)

                if os.name != "nt":
                    (Path(root) / "bureau@linked").symlink_to(self.config_dir, target_is_directory=True)
                    with self.assertLogs(self.backend.LOGGER, level="ERROR"):
                        response = post({**payload, "source_host": "linked"})
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(receive.call_count, 2)

    def test_chat_transfer_revision_failure_rolls_back_import(self):
        token = "t" * 64
        chat_id = str(uuid.uuid4())
        metadata = base64.urlsafe_b64encode(json.dumps({
            "version": 3, "provider": "cli", "chat_id": chat_id, "title": "Chat",
            "source_host": "sender",
        }).encode()).decode()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "CREATE TRIGGER reject_transfer_revision BEFORE INSERT ON bureau_settings "
                "WHEN NEW.key = 'chat_transfer_revision' "
                "BEGIN SELECT RAISE(FAIL, 'revisione non scrivibile'); END"
            )
            db.commit()
        try:
            with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", token), \
                    self.assertLogs(self.backend.LOGGER, level="ERROR"):
                response = isolated_env.test_client(self.backend).post(
                    "https://bureau.example/api/chat-transfers", content=gzip.compress(b'{"type":"user.message"}\n'),
                    headers={**{
                        "Authorization": f"Bearer {token}",
                        "X-Bureau-Transfer-Metadata": metadata,
                    }, "Content-Type": "application/gzip"},
                )
            self.assertEqual(response.status_code, 503)
            self.assertFalse((self.backend.SESSION_STATE_DIR / chat_id).exists())
            self.assertEqual(self.backend.snapshot_running_jobs()["chat_revision"], "")
            with self.backend.DATABASE_SCOPE.open():
                self.assertIsNone(self.backend.get_db().execute(
                    "SELECT 1 FROM chats WHERE id = ?", (chat_id,),
                ).fetchone())
        finally:
            with self.backend.DATABASE_SCOPE.open():
                db = self.backend.get_db()
                db.execute("DROP TRIGGER reject_transfer_revision")
                db.commit()

    def test_chat_transfer_binary_gzip_round_trip(self):
        token = "t" * 64
        chat_id = str(uuid.uuid4())
        transcript = b'{"type":"user.message","data":{"content":"ciao"}}\n'
        payload = {
            "version": 3, "provider": "cli", "chat_id": chat_id,
            "title": "Città 🐈",
            "source_host": "sender",
        }
        recipient = isolated_env.test_client(self.backend)

        class LocalOpener:
            def open(inner_self, request, timeout):
                self.assertEqual(timeout, 60)
                self.assertEqual(request.full_url, "https://bureau.example:7891/api/chat-transfers")
                self.assertEqual(request.get_header("Content-type"), "application/gzip")
                self.assertEqual(gzip.decompress(request.data), transcript)
                response = recipient.post(
                    "https://bureau.example/api/chat-transfers", content=request.data,
                    headers=dict(request.header_items()),
                )
                self.assertEqual(response.status_code, 201, response.json())
                result = io.BytesIO(response.content)
                result.status = response.status_code
                return result

        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", token), \
                patch.object(
                    self.backend.CHAT_TRANSFER_SERVICE, "connection_opener",
                    return_value=LocalOpener(),
                ):
            result = self.backend.send_chat_transfer_request("bureau.example", payload, transcript)
        self.assertEqual(result["title"], "Città 🐈")
        self.assertEqual(
            (self.backend.SESSION_STATE_DIR / chat_id / "events.jsonl").read_bytes(),
            transcript,
        )

    def test_chat_transfer_gzip_size_limit_and_invalid_data(self):
        token = "t" * 64
        payload = {
            "version": 3, "provider": "cli", "chat_id": str(uuid.uuid4()),
            "title": "Limite",
            "source_host": "sender",
        }
        metadata = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()
        headers = {"Authorization": f"Bearer {token}", "X-Bureau-Transfer-Metadata": metadata}
        recipient = isolated_env.test_client(self.backend)
        limit = 50 * 1024 * 1024
        prefix, suffix = b'{"value":"', b'"}\n'
        transcript = prefix + b"a" * (limit - len(prefix) - len(suffix)) + suffix

        def post(body, content_type="application/gzip"):
            return recipient.post(
                "https://bureau.example/api/chat-transfers", content=body, headers={**headers, "Content-Type": content_type},
            )

        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", token), \
                patch.object(
                    self.backend.CHAT_TRANSFER_SERVICE, "receive_transfer",
                ) as receive:
            self.assertEqual(
                self.backend.CHAT_TRANSFER_SERVICE.max_transcript_size, limit,
            )
            self.assertEqual(post(gzip.compress(transcript)).status_code, 201)
            self.assertEqual(len(receive.call_args.args[3]), limit)
            self.assertEqual(post(gzip.compress(transcript + b" ")).status_code, 413)
            self.assertEqual(receive.call_count, 1)
            self.assertEqual(post(b"non gzip").status_code, 400)
            self.assertEqual(post(gzip.compress(b'{"x":1}')[:-3]).status_code, 400)
            self.assertEqual(post(b"{}", "application/json").status_code, 415)
            malformed_headers = {**headers, "X-Bureau-Transfer-Metadata": "%%%"}
            self.assertEqual(recipient.post(
                "https://bureau.example/api/chat-transfers", content=gzip.compress(b'{"x":1}'),
                headers={**malformed_headers, "Content-Type": "application/gzip"},
            ).status_code, 400)
            with patch.object(
                self.backend.CHAT_TRANSFER_SERVICE, "max_transcript_size", 20,
            ):
                concatenated = gzip.compress(b'{"x":1}') + gzip.compress(b" " * 20)
                self.assertEqual(post(concatenated).status_code, 413)
            with patch.object(
                self.backend.CHAT_TRANSFER_SERVICE, "max_request_size", 20,
            ):
                self.assertEqual(post(gzip.compress(b'{"x":1}')).status_code, 413)

    def test_chat_transfer_settings_save_token_encrypted_without_returning_it(self):
        secret_dir = self.config_dir / "chat-transfer-secrets"
        token_path = secret_dir / "token.enc"
        key_path = secret_dir / "key"
        token = "shared-transfer-token-" + "x" * 40
        service = self.configure_chat_transfer_service(replace(
            self.backend.CONFIG, chat_transfer_secret_dir=secret_dir,
            chat_transfer_secret_file=token_path,
            chat_transfer_key_file=key_path, chat_transfer_token="",
            session_state_dir=self.backend.CONFIG.session_state_dir,
        ))
        with patch.object(service, "token_env", ""):
            insecure = self.client.put(
                "http://bureau.example/api/chat-transfer/settings",
                headers={"Cookie": f"session={self.client.cookies['session']}"},
                json={"token": token},
            )
            self.assertEqual(insecure.status_code, 400)
            invalid = self.client.put(
                "https://bureau.example/api/chat-transfer/settings",
                json={"token": "short"},
            )
            self.assertEqual(invalid.status_code, 400)
            response = self.client.put(
                "https://bureau.example/api/chat-transfer/settings",
                json={"token": token},
            )
            self.assertEqual(response.status_code, 200, response.json())
            self.assertNotIn(token, response.text)
            self.assertTrue(token_path.is_file())
            self.assertNotIn(token.encode(), token_path.read_bytes())
            encrypted = token_path.read_bytes()
            key = key_path.read_bytes()
            from cryptography.fernet import Fernet
            self.assertEqual(Fernet(key).decrypt(encrypted).decode(), token)

            status = self.client.get("/api/chat-transfer/settings")
            self.assertEqual(status.status_code, 200)
            self.assertEqual(status.json(), {
                "token_configured": True,
                "token_source": "settings",
            })
            self.assertNotIn(token, status.text)
            self.assertTrue(service.authorized({"Authorization": f"Bearer {token}"}))
            removed = self.client.delete(
                "https://bureau.example/api/chat-transfer/settings",
            )
            self.assertEqual(removed.status_code, 200)
            self.assertFalse(token_path.exists())
            self.assertFalse(removed.json()["token_configured"])

    def test_chat_transfer_token_reveal_requires_authenticated_https_request(self):
        url = "/api/chat-transfer/token"
        https = "https://bureau.example"
        headers = {"X-Bureau-Request": "1"}
        token = "shared-transfer-token-" + "x" * 40
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.post(https + url, headers=headers).status_code, 401)
        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", token):
            self.assertEqual(self.client.post(
                "http://bureau.example" + url,
                headers={**headers, "Cookie": f"session={self.client.cookies['session']}"},
            ).status_code, 400)
            self.assertEqual(self.client.post(
                https + url, headers={"X-Bureau-Request": ""},
            ).status_code, 403)
            self.assertEqual(self.client.post(
                https + url, headers={**headers, "Origin": "https://other.example"},
            ).status_code, 403)
            response = self.client.post(https + url, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {"token": token})
            self.assertEqual(response.headers["Cache-Control"], "private, no-store")

            saved = "saved-token-" + "y" * 40
            self.client.put(
                https + "/api/chat-transfer/settings",
                json={"token": saved},
            )
            response = self.client.post(https + url, headers=headers)
            self.assertEqual(response.json(), {"token": saved})
            self.backend.CHAT_TRANSFER_SERVICE.secret_file.write_bytes(b"invalid")
            response = self.client.post(https + url, headers=headers)
            self.assertEqual(response.status_code, 500)
            self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.backend.CHAT_TRANSFER_SERVICE.secret_file.unlink()
        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", ""):
            response = self.client.post(https + url, headers=headers)
            self.assertEqual(response.status_code, 404)

    def test_chat_transfer_validates_hostname_and_sends_only_staged_history(self):
        for value in ("https://bureau.example", "bureau.example:7891", "bureau/path",
                      "user@bureau", "127.0.0.999"):
            with self.subTest(host=value), self.assertRaises(ValueError):
                self.backend.normalize_chat_transfer_host(value)
        self.assertEqual(
            self.backend.normalize_chat_transfer_host("Bureau.Example"),
            "bureau.example",
        )
        self.assertEqual(
            self.backend.normalize_chat_transfer_host("2001:db8::1"),
            "[2001:db8::1]",
        )

        chat_id = self.insert_chat()
        staging_id = str(uuid.uuid4())
        source_dir = self.config_dir / "source"
        source_dir.mkdir()
        original_dir = self.backend.SESSION_STATE_DIR / chat_id
        original_dir.mkdir()
        original_history = json.dumps({
            "type": "user.message", "data": {"content": "Originale"},
        }) + "\n"
        (original_dir / "events.jsonl").write_text(original_history, newline="\n")

        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", "t" * 64), \
                patch.object(
                    self.backend.CHAT_TRANSFER_SERVICE, "provider_supports",
                    return_value=False,
                ), patch.object(
                    self.backend.sdk_manager, "fork_session",
                ) as fork_session:
            unsupported = self.client.post(
                f"/api/chats/{chat_id}/send", json={"host": "bureau.example"},
            )
        self.assertEqual(unsupported.status_code, 409)
        fork_session.assert_not_called()

        async def fork(_chat_id, _directory, _title):
            staged = self.backend.SESSION_STATE_DIR / staging_id
            staged.mkdir()
            (staged / "events.jsonl").write_text(original_history, newline="\n")
            return staging_id

        async def delete_staging(session_id):
            shutil.rmtree(self.backend.SESSION_STATE_DIR / session_id)

        def run_operation(operation, timeout=60, runner="sdk"):
            return self.backend.asyncio.run(operation())

        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", "t" * 64), \
                patch.object(self.backend, "read_native_chat",
                             return_value={"title": "Chat originale"}), \
                patch.object(self.backend, "chat_working_directory",
                             return_value=str(source_dir)), \
                patch.object(self.backend, "run_sdk_operation", side_effect=run_operation), \
                patch.object(self.backend.sdk_manager, "fork_session",
                             new=AsyncMock(side_effect=fork)), \
                patch.object(self.backend.sdk_manager, "delete_session",
                             new=AsyncMock(side_effect=delete_staging)), \
                patch.object(self.backend, "send_chat_transfer_request",
                             return_value={"chat_id": staging_id}) as send:
            response = self.client.post(f"/api/chats/{chat_id}/send", json={
                "host": "2001:db8::1", "port": 8443,
            })
            with patch.object(
                self.backend.CHAT_TRANSFER_SERVICE, "max_transcript_size", 5,
            ):
                oversized = self.client.post(
                    f"/api/chats/{chat_id}/send", json={"host": "bureau.example"},
                )
            self.assertEqual(oversized.status_code, 413)
            self.assertIn("5 B", oversized.json()["error"])
            self.assertEqual(send.call_count, 1)
            fork_session = self.backend.sdk_manager.fork_session
            self.assertEqual(fork_session.call_args.args[1], str(source_dir.resolve()))
            source_dir.rmdir()
            moved = self.client.post(
                f"/api/chats/{chat_id}/send", json={"host": "2001:db8::1", "port": 8443},
            )
            self.assertEqual(moved.status_code, 200, moved.json())
            self.assertEqual(
                fork_session.call_args.args[1], str(self.backend.SESSION_STATE_DIR.resolve()),
            )
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["chat_id"], staging_id)
        sent_host, payload, transcript = send.call_args.args
        self.assertEqual(sent_host, "[2001:db8::1]")
        self.assertEqual(send.call_args.kwargs, {"port": 8443})
        self.assertEqual(
            set(payload), {"version", "provider", "chat_id", "title", "source_host"},
        )
        self.assertEqual(payload["version"], 3)
        self.assertEqual(
            payload["source_host"],
            self.backend.normalize_chat_transfer_source_host(self.backend.socket.gethostname()),
        )
        self.assertEqual(payload["provider"], "cli")
        self.assertEqual(payload["chat_id"], staging_id)
        self.assertEqual(transcript, original_history.encode())
        self.assertTrue(original_dir.is_dir())
        self.assertFalse((self.backend.SESSION_STATE_DIR / staging_id).exists())
        with self.backend.DATABASE_SCOPE.open():
            self.assertIsNone(self.backend.get_db().execute(
                "SELECT 1 FROM chats WHERE id = ?", (staging_id,),
            ).fetchone())

    def test_chat_transfer_distinguishes_preparation_from_uncertain_delivery(self):
        chat_id = self.insert_chat()
        staging_id = str(uuid.uuid4())
        source_dir = str(self.config_dir)

        async def fork(_chat_id, _directory, _title):
            staged = self.backend.SESSION_STATE_DIR / staging_id
            staged.mkdir()
            (staged / "events.jsonl").write_text('{"type":"user.message"}\n')
            return staging_id

        with patch.object(self.backend.CHAT_TRANSFER_SERVICE, "token_env", "t" * 64), \
                patch.object(self.backend, "read_native_chat",
                             return_value={"title": 'Chat "citata"'}), \
                patch.object(self.backend, "chat_working_directory", return_value=source_dir), \
                self.assertLogs(self.backend.LOGGER, level="ERROR"):
            failures = (
                RuntimeError("fork non riuscito"),
                ssl.SSLCertVerificationError("certificato non valido"),
                urllib.error.HTTPError(
                    "https://example.test", 401, "fork non riuscito", {}, None,
                ),
            )
            for failure in failures:
                with self.subTest(failure=type(failure).__name__), \
                        patch.object(self.backend.sdk_manager, "fork_session",
                                     new=AsyncMock(side_effect=failure)), \
                        patch.object(self.backend, "send_chat_transfer_request") as send:
                    preparation = self.client.post(
                        f"/api/chats/{chat_id}/send", json={"host": "bureau.example"},
                    )
                    self.assertEqual(preparation.status_code, 503)
                    self.assertIn("nessun invio", preparation.json()["error"])
                    send.assert_not_called()

            with patch.object(self.backend.sdk_manager, "fork_session",
                              new=AsyncMock(side_effect=fork)), \
                    patch.object(self.backend.sdk_manager, "delete_session", new=AsyncMock(
                        side_effect=RuntimeError("pulizia non riuscita"))), \
                    patch.object(self.backend, "send_chat_transfer_request", side_effect=
                                 urllib.error.URLError("connessione interrotta")):
                delivery = self.client.post(
                    f"/api/chats/{chat_id}/send", json={"host": "bureau.example"},
                )
                self.assertEqual(delivery.status_code, 502)
                self.assertIn("Invio non confermato", delivery.json()["error"])
                self.assertIn("copia temporanea locale", delivery.json()["error"])
                self.assertNotIn("invio completato", delivery.json()["error"])

    def test_cwd_command_persists_valid_directory_per_chat(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        working_directory = self.config_dir / "directory with spaces"
        working_directory.mkdir()

        result = self.client.post("/api/command", json={
            "command": f"/cwd {working_directory}", "chat_id": chat_id
        })
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["cwd"], str(working_directory.resolve()))
        self.assertEqual(self.client.post("/api/command", json={
            "command": "/cwd", "chat_id": chat_id
        }).json()["cwd"], str(working_directory.resolve()))
        with self.backend.DATABASE_SCOPE.open():
            saved_directory = self.backend.get_db().execute(
                "SELECT working_directory FROM chats WHERE id = ?", (chat_id,)
            ).fetchone()["working_directory"]
        self.assertEqual(saved_directory, str(working_directory.resolve()))

        invalid = self.client.post("/api/command", json={
            "command": "/cwd /path/that/does/not/exist", "chat_id": chat_id
        })
        self.assertEqual(invalid.status_code, 400)
        mismatch = self.client.post("/api/command", json={
            "command": "/cwd", "chat_id": str(uuid.uuid4())
        })
        self.assertEqual(mismatch.status_code, 400)

    def test_directory_picker_lists_only_directories_inside_available_roots(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        project_root = self.config_dir / "projects"
        (project_root / "webchat").mkdir(parents=True)
        (project_root / "android-client").mkdir()
        outside_root = self.config_dir / "outside"
        outside_root.mkdir()
        try:
            (project_root / "outside-link").symlink_to(outside_root, target_is_directory=True)
        except OSError:
            pass
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET working_directory = ? WHERE id = ?",
                (str(project_root), chat_id),
            )
            db.commit()

        response = self.client.get(
            "/api/directories",
            params={"chat_id": chat_id, "path": str(project_root)},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["current"], str(project_root.resolve()))
        self.assertIsNone(response.json()["parent"])
        self.assertEqual(
            [item["name"] for item in response.json()["directories"]],
            ["android-client", "webchat"],
        )
        self.assertEqual(
            self.client.get(
                "/api/directories",
                params={"chat_id": chat_id},
            ).json()["current"],
            str(project_root.resolve()),
        )

        outside = self.client.get(
            "/api/directories",
            params={"chat_id": chat_id, "path": str(self.config_dir.parent)},
        )
        self.assertEqual(outside.status_code, 403)

    def test_directory_picker_starts_at_chat_cwd_even_when_root_is_duplicated(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)
        home = self.config_dir / "picker-home"
        server = home / "server"
        project = home / "project"
        server.mkdir(parents=True)
        project.mkdir()
        with patch.object(self.backend.Path, "home", return_value=home), \
                patch.object(self.backend.Path, "cwd", return_value=server):
            for directory in (home, server, project):
                with self.subTest(directory=directory):
                    with self.backend.DATABASE_SCOPE.open():
                        db = self.backend.get_db()
                        db.execute(
                            "UPDATE chats SET working_directory = ? WHERE id = ?",
                            (str(directory), chat_id),
                        )
                        db.commit()
                    response = self.client.get(
                        "/api/directories", params={"chat_id": chat_id},
                    )
                    self.assertEqual(response.status_code, 200, response.json())
                    self.assertEqual(response.json()["current"], str(directory.resolve()))
                    paths = [root["path"] for root in response.json()["roots"]]
                    self.assertEqual(len(paths), len(set(paths)))

    def test_directory_picker_requires_selected_chat_and_authentication(self):
        chat_id = self.insert_chat()
        mismatch = self.client.get(
            "/api/directories", params={"chat_id": str(uuid.uuid4())}
        )
        self.assertEqual(mismatch.status_code, 400)
        unauthenticated = isolated_env.test_client(self.backend).get("/api/directories")
        self.assertEqual(unauthenticated.status_code, 401)
        self.select_chat(chat_id)
        invalid = self.client.get(
            "/api/directories",
            params={"chat_id": chat_id, "path": "/path/that/does/not/exist"},
        )
        self.assertEqual(invalid.status_code, 404)

    def test_stream_returns_done_event(self):
        chat_id = self.insert_chat()
        self.select_chat(chat_id)

        async def fake_stream(*args, **kwargs):
            yield self.backend.sse({"type": "done", "reply": "ok", "chat_id": chat_id})

        with patch.object(self.backend, "run_copilot_stream_async", side_effect=fake_stream):
            response = self.client.post(
                "/api/chat/stream", data={"message": "ciao", "permissions": "[]"},
            )
            self.assertEqual(response.status_code, 200)
            events = response.text
            self.assertIn('"type": "done"', events)
            response.close()

    def test_native_session_listing_imports_without_overwriting_chat_settings(self):
        chat_id = self.insert_chat(title="Titolo personalizzato")
        other_id = str(uuid.uuid4())
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "UPDATE chats SET permissions = ?, model = ?, tool_permissions = ? WHERE id = ?",
                ('["shell"]', "gpt-6-sol", '["shell(git status)"]', chat_id),
            )
            db.commit()
        for session_id in (chat_id, other_id):
            folder = self.backend.SESSION_STATE_DIR / session_id
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "workspace.yaml").write_text(
                "name: webchat:Importata\ncreated_at: 2026-01-01T00:00:00+00:00\n"
            )
            (folder / "events.jsonl").write_text(json.dumps({
                "type": "user.message", "data": {"content": "Messaggio importato"},
                "timestamp": "2026-01-01T00:00:00+00:00",
            }) + "\n")
        listed = self.client.get("/api/chats")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual({chat["id"] for chat in listed.json()}, {chat_id, other_id})
        imported = next(chat for chat in listed.json() if chat["id"] == other_id)
        self.assertEqual((imported["mode"], imported["permissions"]), ("agent", ["all"]))
        history = self.client.get(f"/api/chats/{other_id}")
        self.assertEqual(history.json()[0]["content"], "Messaggio importato")
        self.assertEqual(history.headers["X-Bureau-Mode"], "agent")
        self.assertEqual(history.headers["X-Bureau-Provider"], "copilot")
        saved = self.client.put(
            f"/api/chats/{other_id}/permissions", json={"mode": "ask", "permissions": []},
        )
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(self.client.get(f"/api/chats/{other_id}").headers["X-Bureau-Mode"], "ask")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            existing = db.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
        self.assertEqual(existing["title"], "Titolo personalizzato")
        self.assertEqual(existing["permissions"], '["shell"]')
        self.assertEqual(existing["model"], "gpt-6-sol")
        self.assertEqual(existing["tool_permissions"], '["shell(git status)"]')

    def test_gzip_compresses_text_assets_and_json_but_not_images(self):
        asset = self.client.get("/app.js")
        with self.client.stream(
            "GET",
            "/app.js", headers={"Accept-Encoding": "gzip"}
        ) as compressed_asset:
            compressed_bytes = b"".join(compressed_asset.iter_raw())
        self.assertEqual(compressed_asset.status_code, 200)
        self.assertEqual(compressed_asset.headers.get("Content-Encoding"), "gzip")
        self.assertEqual(
            int(compressed_asset.headers["Content-Length"]),
            len(compressed_bytes),
        )
        self.assertIn("Accept-Encoding", compressed_asset.headers.get("Vary", ""))
        self.assertNotIn("ETag", compressed_asset.headers)
        self.assertEqual(gzip.decompress(compressed_bytes), asset.content)
        self.assertEqual(asset.headers.get("Content-Encoding"), None)
        self.assertIn("Accept-Encoding", asset.headers.get("Vary", ""))
        asset.close()
        compressed_asset.close()
        gzip_refused = self.client.get(
            "/app.js", headers={"Accept-Encoding": "gzip;q=0"}
        )
        self.assertNotIn("Content-Encoding", gzip_refused.headers)
        self.assertIn("Accept-Encoding", gzip_refused.headers.get("Vary", ""))
        gzip_refused.close()

        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.executemany(
                "INSERT INTO chats (id, title, created_at, provider) "
                "VALUES (?, ?, ?, 'studio')",
                [
                    (str(uuid.uuid4()), "Titolo " * 60, "2026-01-01T00:00:00Z")
                    for _ in range(8)
                ],
            )
            db.commit()
        with patch.object(self.backend, "native_sessions", return_value=[]), \
                patch.object(self.backend, "claude_status", return_value=(None, None)):
            plain_json = self.client.get("/api/chats")
            compressed_json = self.client.get(
                "/api/chats", headers={"Accept-Encoding": "gzip"}
            )
        self.assertGreater(len(plain_json.content), 1024)
        self.assertIn("Accept-Encoding", plain_json.headers.get("Vary", ""))
        self.assertEqual(compressed_json.headers.get("Content-Encoding"), "gzip")
        self.assertEqual(compressed_json.content, plain_json.content)

        image = self.client.get(
            "/icon-192.png", headers={"Accept-Encoding": "gzip"}
        )
        self.assertEqual(image.status_code, 200)
        self.assertNotIn("Content-Encoding", image.headers)
        image.close()

    def test_gzip_static_conditional_responses_preserve_vary(self):
        asset = self.client.get("/app.js")
        validators = {
            "If-None-Match": asset.headers["ETag"],
            "If-Modified-Since": asset.headers["Last-Modified"],
        }
        asset.close()
        for validator, value in validators.items():
            for encoding in (None, "gzip", "gzip;q=0"):
                with self.subTest(validator=validator, encoding=encoding):
                    headers = {validator: value}
                    if encoding is not None:
                        headers["Accept-Encoding"] = encoding
                    response = self.client.get("/app.js", headers=headers)
                    self.assertEqual(response.status_code, 304)
                    self.assertEqual(response.content, b"")
                    self.assertIn(
                        "Accept-Encoding", response.headers.get("Vary", ""),
                    )
                    self.assertNotIn("Content-Encoding", response.headers)
                    response.close()

    def test_sidebar_reuses_cached_native_summary_until_session_files_change(self):
        chat_id = str(uuid.uuid4())
        folder = self.backend.SESSION_STATE_DIR / chat_id
        folder.mkdir(parents=True)
        (folder / "workspace.yaml").write_text(
            "name: webchat:Cache\ncreated_at: 2026-01-01T00:00:00+00:00\n"
            "cwd: /work/progetto\n"
        )
        events_path = folder / "events.jsonl"
        events_path.write_text(json.dumps({
            "type": "user.message", "data": {"content": "Primo messaggio"},
            "timestamp": "2026-01-01T00:00:00+00:00",
        }) + "\n")

        with patch.object(
            self.backend, "read_native_chat", wraps=self.backend.read_native_chat
        ) as read_chat:
            first = self.client.get("/api/chats")
            self.assertEqual(first.status_code, 200)
            self.assertEqual(read_chat.call_count, 1)
            second = self.client.get("/api/chats")
            self.assertEqual(second.status_code, 200)
            self.assertEqual(read_chat.call_count, 1)

            with events_path.open("a") as events_file:
                events_file.write(json.dumps({
                    "type": "assistant.message",
                    "data": {"content": "Risposta", "model": "gpt-test"},
                    "timestamp": "2026-01-02T00:00:00+00:00",
                }) + "\n")
            updated = self.client.get("/api/chats")
            self.assertEqual(updated.status_code, 200)
            self.assertEqual(read_chat.call_count, 2)

        cached_chat = next(chat for chat in updated.json() if chat["id"] == chat_id)
        self.assertEqual(cached_chat["title"], "Cache")
        self.assertEqual(cached_chat["cwd"], "/work/progetto")
        self.assertEqual(cached_chat["last_message_at"], "2026-01-02T00:00:00+00:00")

    def test_chat_history_is_read_from_native_session_files(self):
        chat_id = str(uuid.uuid4())
        folder = self.backend.SESSION_STATE_DIR / chat_id
        folder.mkdir()
        (folder / "workspace.yaml").write_text("name: Chat nativa\n")
        messages = [
            {"type": "user.message", "data": {"content": "parola%letterale"}},
            {"type": "assistant.reasoning",
             "data": {"content": "Ho controllato il file allegato."}},
            {"type": "assistant.message", "data": {
                "content": "Prima risposta",
                "reasoningText": "Ho controllato il file allegato.",
            }},
            {"type": "assistant.message", "data": {"content": "Risposta"}},
            {"type": "assistant.message", "data": {
                "content": "", "reasoningText": "Ho controllato un altro documento.",
            }},
            {"type": "session.task_complete", "timestamp": "2026-01-02T00:00:01Z",
             "data": {"success": True, "summary": "Implementazione completata"}},
            {"type": "session.task_complete", "timestamp": "2026-01-02T00:00:01.500Z",
             "data": {"success": False, "summary": "Task bloccato"}},
            {"type": "session.info", "timestamp": "2026-01-02T00:00:02Z",
             "data": {"infoType": "test", "message": "Informazione"}},
            {"type": "session.warning", "timestamp": "2026-01-02T00:00:03Z",
             "data": {"warningType": "test", "message": "Avviso"}},
            {"type": "session.error", "timestamp": "2026-01-02T00:00:04Z",
             "data": {"errorType": "test", "message": "Errore"}},
        ]
        (folder / "events.jsonl").write_text(
            "".join(json.dumps(message) + "\n" for message in messages)
        )
        history = self.client.get(f"/api/chats/{chat_id}")
        self.assertEqual(history.status_code, 200)
        self.assertEqual([message["content"] for message in history.json()],
                         [
                             "parola%letterale", "Ho controllato il file allegato.",
                             "Prima risposta", "Risposta",
                             "Ho controllato un altro documento.",
                             "Implementazione completata", "Task bloccato",
                             "Informazione", "Avviso", "Errore",
                         ])
        self.assertEqual([message["role"] for message in history.json()],
                         ["user", "thought", "bot", "bot", "thought", "status",
                          "status", "status", "status", "status"])
        self.assertEqual(
            [(message["status_title"], message["content"]) for message in history.json()[5:]],
            [
                ("Attività completata", "Implementazione completata"),
                ("Attività incompleta", "Task bloccato"),
                ("Informazione Copilot", "Informazione"),
                ("Avviso Copilot", "Avviso"),
                ("Errore Copilot", "Errore"),
            ],
        )

    def test_attachment_limit(self):
        files = [("files", (f"{index}.txt", b"x")) for index in range(6)]
        response = self.client.post(
            "/api/chat/stream", data={"message": "ciao", "permissions": "[]"}, files=files,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())


if __name__ == "__main__":
    unittest.main()
