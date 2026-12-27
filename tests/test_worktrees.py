import isolated_env
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class WorktreeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.repository = root / "progetto"
        (self.repository / "src").mkdir(parents=True)
        (self.repository / "src" / "a.txt").write_text("uno\n", encoding="utf-8")
        self.git("init", "-b", "main")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")
        self.git("config", "commit.gpgsign", "false")
        (root / "home").mkdir()
        self.backend = isolated_env.create_test_backend(self, home=str(root / "home"))
        self.client = isolated_env.test_client(self.backend, base_url="https://localhost")
        self.client.post("/api/login", json={"password": isolated_env.TEST_PASSWORD})
        self.headers = {"X-Bureau-Request": "1"}

    def git(self, *arguments, cwd=None):
        return subprocess.run(
            ["git", *arguments], cwd=cwd or self.repository, check=True,
            capture_output=True, text=True,
        ).stdout.strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-m", "Inizio")

    def create(self, directory=None):
        return self.client.post("/api/new-chat", headers=self.headers, json={
            "provider": "copilot", "worktree": True, "cwd": str(directory or self.repository),
        })

    def delete(self, chat_id):
        module = self.backend.PROVIDER_REGISTRY.module("copilot")
        with patch.object(module.instance, "delete_session", create=True):
            response = self.client.delete(f"/api/chats/{chat_id}", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.json())
        return response.json()

    def branches(self):
        return self.git("branch", "--format=%(refname:short)").splitlines()

    def test_repository_without_commits_is_refused(self):
        self.assertFalse(self.backend.WORKTREES.available(str(self.repository)))
        self.assertFalse(self.backend.WORKTREES.available(str(self.repository.parent)))
        response = self.create()
        self.assertEqual(response.status_code, 409)
        self.assertIn("error", response.json())

    def test_clean_worktree_is_removed_with_its_last_chat(self):
        self.commit()
        created = self.create(self.repository / "src").json()
        directory = Path(created["cwd"])
        self.assertEqual((directory / "a.txt").read_text(encoding="utf-8"), "uno\n")
        self.assertTrue(directory.is_relative_to(self.backend.WORKTREES.root.resolve()))
        self.assertEqual(self.git("status", "--porcelain"), "")
        chats = [{"cwd": str(directory)}, {"cwd": str(self.repository)}, {"cwd": None}]
        with self.backend.DATABASE_SCOPE.open():
            self.backend.WORKTREES.annotate(self.backend.get_db(), chats)
        self.assertEqual(chats[0]["worktree"]["source"], str(self.repository / "src"))
        self.assertTrue(chats[0]["worktree"]["branch"].startswith("bureau/chat-"))
        self.assertNotIn("worktree", chats[1])
        second = self.client.post("/api/new-chat", headers=self.headers, json={
            "provider": "copilot", "cwd": str(directory)}).json()
        self.assertNotIn("worktree_kept", self.delete(created["chat_id"]))
        self.assertTrue(directory.is_dir())
        self.delete(second["chat_id"])
        self.assertFalse(directory.exists())
        self.assertEqual(self.branches(), ["main"])

    def test_uncommitted_work_keeps_the_worktree_and_commits_keep_the_branch(self):
        self.commit()
        dirty, committed = self.create().json(), self.create().json()
        (Path(dirty["cwd"]) / "nuovo.txt").write_text("bozza", encoding="utf-8")
        self.assertEqual(self.delete(dirty["chat_id"])["worktree_kept"], dirty["cwd"])
        self.assertTrue((Path(dirty["cwd"]) / "nuovo.txt").is_file())
        directory = Path(committed["cwd"])
        (directory / "src" / "a.txt").write_text("due\n", encoding="utf-8")
        self.git("commit", "-am", "Lavoro", cwd=directory)
        branch = self.git("branch", "--show-current", cwd=directory)
        self.assertNotIn("worktree_kept", self.delete(committed["chat_id"]))
        self.assertFalse(directory.exists())
        self.assertIn(branch, self.branches())

    def test_worktrees_of_unsent_chats_are_pruned_after_a_day(self):
        self.commit()
        service = self.backend.WORKTREES
        unsent, sent = (Path(self.create().json()["cwd"]) for _ in range(2))
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chat_jobs (id, chat_id, status, owner_pid) "
                "SELECT 'job', id, 'done', 0 FROM chats WHERE working_directory = ?", (str(sent),),
            )
            db.commit()
            service.prune(db)
            self.assertTrue(unsent.is_dir())
            with patch.object(service, "clock", return_value=service.clock() + 90000):
                service.prune(db)
        self.assertFalse(unsent.exists())
        self.assertTrue(sent.is_dir())


if __name__ == "__main__":
    unittest.main()
