import isolated_env
import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch


class SessionNameTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.backend = isolated_env.create_test_backend(self, home=self.tempdir.name)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO bureau_settings (key, value) "
                "VALUES ('autoname_runner', 'studio')"
            )
            db.commit()
        self.state_dir = self.backend.SESSION_STATE_DIR
        self.session_id = str(uuid.uuid4())
        self.folder = self.state_dir / self.session_id
        self.folder.mkdir(parents=True)
        self.workspace = self.folder / "workspace.yaml"

    def test_rename_removes_all_old_name_continuations(self):
        for old_name in (
            'name: Vecchio titolo\n  testo con # commento\n\n  [Istruzioni: testo]\n',
            'name: >-\n  Vecchio titolo\n  altre righe\n\n',
            'name: |\n  Vecchio titolo\n  altre righe\n',
            'name: Vecchio titolo\n',
        ):
            with self.subTest(old_name=old_name):
                self.workspace.write_text(
                    f"id: {self.session_id}\n{old_name}"
                    "user_named: false\ncreated_at: 2026-10-07T07:07:59.287Z\n"
                )
                self.backend.write_session_name(self.session_id, "Luna frontend")
                self.assertEqual(
                    self.workspace.read_text(),
                    f'id: {self.session_id}\nname: "Luna frontend"\n'
                    "user_named: false\ncreated_at: 2026-10-07T07:07:59.287Z\n",
                )

    def test_special_characters_round_trip(self):
        for title in (
            'Titolo: con # commento',
            '"Citazione" e \\percorso',
            'true',
            '[titolo]',
            'Prima riga\nSeconda riga\tfine',
            'Caff\u00e8 \U0001f319',
            'Separatori \u0085 \u2028 \u2029 e controllo \x80',
        ):
            with self.subTest(title=title):
                self.workspace.write_text(f"id: {self.session_id}\nname: Vecchio\n", encoding="utf-8")
                self.backend.write_session_name(self.session_id, title)
                lines = self.workspace.read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(lines), 2)
                self.assertEqual(json.loads(lines[1].removeprefix("name: ")), title)
                self.assertEqual(self.backend.read_session_metadata(self.folder)["name"], title)

    def test_missing_name_preserves_other_metadata(self):
        self.workspace.write_text(f"id: {self.session_id}\nuser_named: false\n")
        self.backend.write_session_name(self.session_id, "Nuovo")
        self.assertEqual(
            self.workspace.read_text(),
            f'name: "Nuovo"\nid: {self.session_id}\nuser_named: false\n',
        )

    def test_explicit_rename_marks_session_user_named(self):
        self.workspace.write_text(
            f"id: {self.session_id}\nuser_named: false\n"
        )
        self.backend.write_session_name(
            self.session_id, "Titolo scelto", user_named=True
        )
        self.assertIn("user_named: true\n", self.workspace.read_text())

    def test_legacy_unquoted_name_is_unchanged(self):
        self.workspace.write_text("name: webchat:Importata\n")
        self.assertEqual(
            self.backend.read_session_metadata(self.folder)["name"], "webchat:Importata"
        )

    def test_renamed_chat_keeps_its_display_title_and_messages(self):
        self.workspace.write_text(
            "name: Titolo originale\n  continuazione\n\n  [Istruzioni: testo]\n"
            "created_at: 2026-10-07T07:07:59.287Z\n"
        )
        event = {
            "type": "user.message",
            "timestamp": "2026-10-07T07:07:59.287Z",
            "data": {"content": "Messaggio da conservare"},
        }
        events = self.folder / "events.jsonl"
        events.write_text(json.dumps(event) + "\n")
        original_events = events.read_bytes()
        title = 'Luna: "frontend" #1'
        self.backend.write_session_name(self.session_id, title)
        chat = self.backend.read_native_chat(self.session_id, include_messages=False)
        self.assertEqual(chat["title"], title)
        self.assertEqual(chat["created_at"], event["timestamp"])
        self.assertEqual(events.read_bytes(), original_events)

    def test_multiline_yaml_name_is_read_as_one_line_chat_title(self):
        self.workspace.write_text(
            "name: |-\n"
            "  Un prompt lungo per una nuova chat\n"
            "  con altre righe\n"
            "  [Istruzioni: testo di sistema]\n"
            "user_named: false\n"
            "created_at: 2026-10-07T07:07:59.287Z\n"
        )
        event = {
            "type": "user.message",
            "timestamp": "2026-10-07T07:07:59.287Z",
            "data": {"content": "Un prompt lungo per una nuova chat"},
        }
        events = self.folder / "events.jsonl"
        events.write_text(json.dumps(event) + "\n")

        metadata = self.backend.read_session_metadata(self.folder)
        chat = self.backend.read_native_chat(self.session_id, include_messages=False)
        self.assertEqual(
            metadata["name"],
            "Un prompt lungo per una nuova chat\n"
            "con altre righe\n"
            "[Istruzioni: testo di sistema]",
        )
        self.assertEqual(
            chat["title"],
            "Un prompt lungo per una nuova chat con altre righe [Istruzioni: testo di sistema]",
        )
        self.assertNotIn("|-", chat["title"])

    def test_autoname_command_updates_native_cli_session_name(self):
        self.workspace.write_text(
            f"id: {self.session_id}\n"
            "name: Titolo iniziale\n"
            "user_named: false\n"
            "created_at: 2026-10-07T07:07:59.287Z\n"
        )
        events = self.folder / "events.jsonl"
        events.write_text(json.dumps({
            "type": "user.message",
            "timestamp": "2026-10-07T07:07:59.287Z",
            "data": {"content": "Risolvi l'errore del servizio."},
        }) + "\n")
        client = isolated_env.test_client(self.backend)
        isolated_env.login(client)
        isolated_env.select_chat(client, self.session_id)
        with patch.object(
            self.backend.DIRECTLINE_SERVICE, "prompt",
            return_value="Troubleshoot Copilot service",
        ):
            response = client.post("/api/command", json={
                "command": "/autoname", "chat_id": self.session_id,
            })
        self.assertEqual(response.status_code, 200, response.json())
        metadata = self.backend.read_session_metadata(self.folder)
        self.assertEqual(metadata["name"], "Troubleshoot Copilot service")
        self.assertEqual(metadata["user_named"], "true")


if __name__ == "__main__":
    unittest.main()
