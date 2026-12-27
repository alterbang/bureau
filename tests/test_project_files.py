import isolated_env
import logging
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

from bureau.services.project_files import ProjectFilesService


class ProjectFilesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        for path in ("app.py", "src/application.js", "src/map.py", "docs/app/guida.md",
                     "node_modules/app.js", ".segreta/app.txt", "ignorato/app.log"):
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text("x", encoding="utf-8")
        self.service = ProjectFilesService(
            run_process=subprocess.run, logger=logging.getLogger("test"),
        )

    def test_folder_search_ranks_names_and_skips_hidden_directories(self):
        self.service._git_files = lambda _root: None
        self.assertEqual(self.service.search(self.root, "APP"), [
            "app.py", "ignorato/app.log", "src/application.js", "docs/app/guida.md",
        ])
        self.assertEqual(self.service.search(self.root, "src\\m"), ["src/map.py"])
        self.assertEqual(self.service.search(self.root, "assente"), [])

    def test_git_search_respects_ignored_and_deleted_files(self):
        def git(*arguments):
            subprocess.run(["git", *arguments], cwd=self.root, check=True, capture_output=True)

        git("init")
        (self.root / ".gitignore").write_text("ignorato/\nnode_modules/\n", encoding="utf-8")
        git("add", "app.py", "src/map.py")
        (self.root / "app.py").unlink()
        results = self.service.search(self.root, "ap")
        self.assertNotIn("app.py", results)
        self.assertIn("src/application.js", results)
        self.assertIn("src/map.py", results)
        self.assertFalse(any("ignorato" in path or "node_modules" in path for path in results))

    def test_route_uses_the_chat_directory(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        backend = isolated_env.create_test_backend(self, home=home.name)
        client = isolated_env.test_client(backend, base_url="https://localhost")
        self.assertEqual(client.get("/api/project-files").status_code, 401)
        self.assertEqual(client.post(
            "/api/login", json={"password": isolated_env.TEST_PASSWORD}).status_code, 200)
        chat_id = str(uuid.uuid4())
        with backend.DATABASE_SCOPE.open():
            db = backend.get_db()
            db.execute(
                "INSERT INTO chats (id, title, created_at, provider, working_directory) "
                "VALUES (?, 'Chat', '2026-01-01', 'claude', ?)", (chat_id, str(self.root)),
            )
            db.commit()
        response = client.get("/api/project-files", params={"chat_id": chat_id, "query": "map"})
        self.assertEqual((response.status_code, response.json()), (200, {"files": ["src/map.py"]}))
        self.assertEqual(client.get(
            "/api/project-files", params={"chat_id": "../x"}).status_code, 400)
        self.assertEqual(client.get(
            "/api/project-files", params={"query": "x" * 300}).status_code, 400)


if __name__ == "__main__":
    unittest.main()
