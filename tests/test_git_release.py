import isolated_env
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from bureau.services.git_release import release_command


class GitReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.remote = root / "remote.git"
        self.repo = root / "repo"
        subprocess.run(["git", "init", "--bare", "-q", str(self.remote)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True)
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", f"url.file://{self.remote}.insteadOf", "https://github.com/owner/repo.git")
        self.git("remote", "add", "origin", "https://github.com/owner/repo.git")
        (self.repo / "file").write_text("initial")
        self.git("add", "file")
        self.git("commit", "-qm", "initial")
        self.git("push", "-q", "origin", "main")
        self.gh_calls = []
        self.fail_release = False

        def run(args, **kwargs):
            if args[:5] == ["git", "remote", "get-url", "--push", "--all"]:
                return subprocess.CompletedProcess(args, 0, "https://github.com/owner/repo.git\n", "")
            if args[0] == "gh":
                self.gh_calls.append(args)
                if args[1] == "api":
                    return subprocess.CompletedProcess(args, 0, "owner/repo\n", "")
                return subprocess.CompletedProcess(args, int(self.fail_release), "", "release failed")
            return subprocess.run(args, **kwargs)

        self.service = SimpleNamespace(
            run_process=run, environment={}, github_auth_lock=threading.Lock(),
            load_default_user=lambda _db: "", switch_repository_github_account=lambda *_: None,
        )

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True, text=True,
        ).stdout.strip()

    def command(self, confirmation=None):
        return release_command(self.service, self.repo, None, "release notes", confirmation)

    def test_confirmed_release_and_tag_version_selection(self):
        self.git("tag", "v1.9.0")
        self.git("tag", "v1.10.0")
        self.git("tag", "v2.0.0-rc.1")
        body, status = self.command()
        self.assertEqual(status, 200)
        proposal = body["release_confirmation"]
        self.assertEqual(proposal["tag"], "v1.10.1")
        self.assertEqual(self.git("tag", "--list", "v1.10.1"), "")
        self.assertEqual([call[1] for call in self.gh_calls], ["api"])
        body, status = self.command(proposal)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.git("rev-parse", "v1.10.1^{commit}"), proposal["head"])
        self.assertEqual(self.git("ls-remote", "--tags", "origin", "refs/tags/v1.10.1^{}"),
                         f"{proposal['head']}\trefs/tags/v1.10.1^{{}}")
        self.assertEqual(self.gh_calls[-1], [
            "gh", "release", "create", "v1.10.1", "--repo", "owner/repo",
            "--verify-tag", "--title", "v1.10.1", "--notes", "release notes",
        ])

    def test_first_release_and_stale_confirmation(self):
        proposal = self.command()[0]["release_confirmation"]
        self.assertEqual(proposal["tag"], "v0.1.0")
        self.git("tag", "v0.1.0")
        body, status = self.command(proposal)
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["$bureau_message"], "api.git.releaseChanged")
        self.assertFalse(any(call[1] == "release" for call in self.gh_calls))

    def test_dirty_and_unpushed_are_rejected(self):
        (self.repo / "file").write_text("change")
        self.assertEqual(self.command()[1], 409)
        self.git("add", "file")
        self.git("commit", "-qm", "new")
        body, status = self.command()
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["$bureau_message"], "api.git.releasePushRequired")

    def test_remote_tag_added_after_confirmation_is_not_overwritten(self):
        proposal = self.command()[0]["release_confirmation"]
        subprocess.run(
            ["git", "--git-dir", str(self.remote), "tag", "v0.1.0", proposal["head"]],
            check=True,
        )
        body, status = self.command(proposal)
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["$bureau_message"], "api.git.releaseChanged")
        self.assertEqual(self.git("tag", "--list"), "")
        self.assertFalse(any(call[1] == "release" for call in self.gh_calls))

    def test_release_failure_reports_existing_tag_without_retry(self):
        proposal = self.command()[0]["release_confirmation"]
        self.fail_release = True
        body, status = self.command(proposal)
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["$bureau_message"], "api.git.releasePartial")
        self.assertEqual(self.git("rev-parse", "v0.1.0^{commit}"), proposal["head"])
        self.assertEqual(sum(call[1] == "release" for call in self.gh_calls), 1)


if __name__ == "__main__":
    unittest.main()
