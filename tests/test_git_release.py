import isolated_env
import json
import os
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
        self.release_prompts = []
        self.generated_notes = []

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
            run_process=run, environment={"PATH": os.environ["PATH"]}, github_auth_lock=threading.Lock(),
            load_default_user=lambda _db: "", switch_repository_github_account=lambda *_: None,
            build_release_prompt=lambda tag, previous_tag, commits, _db: (
                self.release_prompts.append((tag, previous_tag, commits))
                or f"release prompt for {tag}"
            ),
            build_release_revision_prompt=lambda draft, user_request, _db: (
                f"Draft: {draft}\nRequest: {user_request}"
            ),
            generate_release_notes=lambda prompt, _db: (
                self.generated_notes.append(prompt)
                or "### Added\n\n- Generated release note"
            ),
        )

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True, text=True,
        ).stdout.strip()

    def command(self, confirmation=None, version=None, revision=None):
        return release_command(self.service, self.repo, None, version, confirmation, revision)

    def test_confirmed_release_and_tag_version_selection(self):
        self.git("tag", "v1.9.0")
        self.git("tag", "v1.10.0")
        self.git("tag", "v2.0.0-rc.1")
        body, status = self.command()
        self.assertEqual(status, 200)
        proposal = body["release_confirmation"]
        self.assertEqual(proposal["tag"], "v1.10.1")
        self.assertTrue(proposal["generated"])
        self.assertEqual(self.git("tag", "--list", "v1.10.1"), "")
        self.assertEqual([call[1] for call in self.gh_calls], ["api"])
        body, status = self.command(proposal)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.git("rev-parse", "v1.10.1^{commit}"), proposal["head"])
        self.assertEqual(self.git("ls-remote", "--tags", "origin", "refs/tags/v1.10.1^{}"),
                         f"{proposal['head']}\trefs/tags/v1.10.1^{{}}")
        self.assertEqual(self.gh_calls[-1], [
            "gh", "release", "create", "v1.10.1", "--repo", "owner/repo",
            "--verify-tag", "--title", "v1.10.1", "--notes", proposal["message"],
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

    def test_release_notes_are_generated_once_and_reused_for_confirmation(self):
        body, status = self.command()
        self.assertEqual(status, 200, body)
        proposal = body["release_confirmation"]
        self.assertTrue(proposal["generated"])
        self.assertEqual(proposal["message"], "### Added\n\n- Generated release note")
        self.assertEqual(self.release_prompts[0][0:2], ("v0.1.0", ""))
        self.assertIn("initial", self.release_prompts[0][2])
        self.assertEqual(len(self.generated_notes), 1)

        body, status = self.command(proposal)
        self.assertEqual(status, 200, body)
        self.assertEqual(len(self.generated_notes), 1)
        self.assertEqual(self.gh_calls[-1][-1], proposal["message"])

    def test_release_notes_context_starts_after_latest_stable_tag(self):
        self.git("tag", "v0.4.0")
        (self.repo / "feature").write_text("feature")
        self.git("add", "feature")
        self.git("commit", "-qm", "add release feature")
        self.git("push", "-q", "origin", "main")

        body, status = self.command()

        self.assertEqual(status, 200, body)
        proposal = body["release_confirmation"]
        self.assertEqual(proposal["tag"], "v0.4.1")
        self.assertEqual(self.release_prompts[0][0:2], ("v0.4.1", "v0.4.0"))
        self.assertIn("add release feature", self.release_prompts[0][2])
        self.assertNotIn("initial", self.release_prompts[0][2])

    def test_explicit_version_generates_and_publishes_notes(self):
        body, status = self.command(version="0.9.0")
        self.assertEqual(status, 200, body)
        proposal = body["release_confirmation"]
        self.assertEqual(proposal["tag"], "v0.9.0")
        self.assertEqual(self.release_prompts[0][0], "v0.9.0")
        body, status = self.command(proposal, version="0.9.0")
        self.assertEqual(status, 200, body)
        self.assertEqual(len(self.generated_notes), 1)
        self.assertEqual(self.gh_calls[-1][-1], proposal["message"])

    def test_explicit_version_rejects_existing_local_or_remote_tag(self):
        self.git("tag", "v0.8.0")
        subprocess.run(
            ["git", "--git-dir", str(self.remote), "tag", "v0.9.0",
             self.git("rev-parse", "HEAD")],
            check=True,
        )
        for version in ("v0.8.0", "0.9.0"):
            with self.subTest(version=version):
                body, status = self.command(version=version)
                self.assertEqual(status, 409)
                self.assertEqual(body["error"]["$bureau_message"], "api.git.releaseTagExists")
        self.assertEqual(self.generated_notes, [])

    def test_explicit_version_rechecks_tag_and_base_before_publication(self):
        for added_tag in ("v0.8.0", "v0.9.0"):
            with self.subTest(added_tag=added_tag):
                proposal = self.command(version="v0.9.0")[0]["release_confirmation"]
                self.assertEqual(proposal["tag"], "v0.9.0")
                self.git("tag", added_tag)
                body, status = self.command(proposal, version="v0.9.0")
                self.assertEqual(status, 409)
                self.assertEqual(body["error"]["$bureau_message"], "api.git.releaseChanged")
                self.git("tag", "-d", added_tag)
        self.assertFalse(any(call[1] == "release" for call in self.gh_calls))

    def test_revision_requires_confirmation_and_reuses_revised_notes(self):
        proposal = self.command()[0]["release_confirmation"]
        self.service.generate_release_notes = lambda prompt, _db: (
            self.generated_notes.append(prompt) or "### Changed\n\n- Revised"
        )
        body, status = self.command(proposal, revision="Shorten the note")
        self.assertEqual(status, 200, body)
        revised = body["release_confirmation"]
        self.assertEqual(revised["message"], "### Changed\n\n- Revised")
        self.assertIn("Shorten the note", self.generated_notes[-1])
        revision_draft = self.generated_notes[-1].split("Draft: ", 1)[1].splitlines()[0]
        self.assertEqual(json.loads(revision_draft), proposal["message"])
        self.assertFalse(any(call[1] == "release" for call in self.gh_calls))
        body, status = self.command(revised)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.gh_calls[-1][-1], revised["message"])

    def test_revision_rejects_stale_or_invalid_requests_before_generation(self):
        proposal = self.command()[0]["release_confirmation"]
        self.assertEqual(self.command(proposal, revision="  ")[1], 400)
        self.git("tag", "v0.1.0")
        body, status = self.command(proposal, revision="Shorten")
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["$bureau_message"], "api.git.releaseChanged")
        self.assertEqual(len(self.generated_notes), 1)


if __name__ == "__main__":
    unittest.main()
