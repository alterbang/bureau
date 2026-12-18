import isolated_env
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
import uuid
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from bureau.core.service_result import LocalizedRuntimeError, localized_message
from bureau.services.service_control import ServiceControlService
from utilities import update_release
from service_updates import (
    UpdatePreconditionError, apply_repository_update, github_repository_from_url,
    inspect_update_repository, read_github_releases, run_update_command, update_git,
)


class RepositoryUpdateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.remote, self.author, self.clone = (root / name for name in ("remote", "author", "clone"))
        self.git(root, "init", "--bare", "--initial-branch=main", str(self.remote))
        self.git(root, "clone", str(self.remote), str(self.author))
        self.commit(self.author, "iniziale")
        self.git(self.author, "push", "-u", "origin", "main")
        self.git(self.author, "tag", "v1.0.0")
        self.git(self.author, "push", "origin", "v1.0.0")
        self.git(root, "clone", str(self.remote), str(self.clone))
        self.git(
            self.clone, "config",
            f"url.file://{self.remote}.insteadOf",
            "https://github.com/example-owner/bureau.git",
        )
        self.git(
            self.clone, "remote", "set-url", "origin",
            "https://github.com/example-owner/bureau.git",
        )
        self.releases = [self.release(1, "v1.0.0", "versione iniziale")]
        self.release_reader = patch(
            "service_updates.read_github_releases",
            side_effect=lambda *_args: list(self.releases),
        )
        self.release_reader.start()
        self.addCleanup(self.release_reader.stop)

    def git(self, directory, *arguments):
        return subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
             "-c", "commit.gpgsign=false", *arguments],
            cwd=directory, capture_output=True, text=True, check=True,
        ).stdout.strip()

    def commit(self, directory, content):
        (directory / "file.txt").write_text(content, encoding="utf-8")
        self.git(directory, "add", "file.txt")
        self.git(directory, "commit", "-m", content)

    @staticmethod
    def release(release_id, tag, body, *, draft=False, prerelease=False):
        return {
            "id": release_id, "tag_name": tag, "body": body,
            "draft": draft, "prerelease": prerelease,
        }

    def publish(self, message="novita", version="1.0.1", *, annotated=False):
        self.commit(self.author, message)
        tag = f"v{version}"
        if annotated:
            self.git(self.author, "tag", "-a", tag, "-m", message)
        else:
            self.git(self.author, "tag", tag)
        self.git(self.author, "push", "origin", "main", tag)
        self.releases.insert(0, self.release(len(self.releases) + 1, tag, message))

    def test_selects_stable_release_and_fast_forwards_exact_tag_commit(self):
        before = self.git(self.clone, "rev-parse", "HEAD")
        self.publish()
        status = inspect_update_repository(self.clone)
        self.assertEqual(status["branch"], "main")
        self.assertEqual(status["repository"], "example-owner/bureau")
        self.assertEqual(status["installed_version"], "1.0.0")
        self.assertEqual(status["version"], "1.0.1")
        self.assertEqual(status["tag"], "v1.0.1")
        self.assertTrue(status["available"])
        self.assertIsNone(status["blocked"])
        self.assertEqual(status["notes"], "novita")
        self.assertEqual(self.git(self.clone, "rev-parse", "HEAD"), before)
        apply_repository_update(self.clone, status)
        self.assertEqual(self.git(self.clone, "rev-parse", "HEAD"), status["target"])
        self.assertEqual(self.git(self.clone, "branch", "--show-current"), "main")
        updated = inspect_update_repository(self.clone)
        self.assertFalse(updated["available"])
        self.assertEqual(updated["installed_version"], "1.0.1")

    def test_dirty_and_untracked_files_block_update_without_overwriting(self):
        self.publish()
        status = inspect_update_repository(self.clone)
        for filename in ("file.txt", "untracked.txt"):
            path = self.clone / filename
            path.write_text("locale", encoding="utf-8")
            self.assertIsNotNone(inspect_update_repository(self.clone)["blocked"])
            with self.assertRaises(RuntimeError) as error:
                apply_repository_update(self.clone, status)
            self.assertEqual(
                error.exception.message,
                localized_message("service.update.localChanges"),
            )
            self.assertEqual(path.read_text(encoding="utf-8"), "locale")
            if filename == "file.txt":
                self.git(self.clone, "restore", "file.txt")
            else:
                path.unlink()

    def test_divergent_release_is_blocked_without_changing_head(self):
        self.commit(self.clone, "locale")
        self.publish()
        status = inspect_update_repository(self.clone)
        self.assertTrue(status["available"])
        self.assertEqual(status["state"], "diverged")
        head = self.git(self.clone, "rev-parse", "HEAD")
        with self.assertRaises(RuntimeError) as error:
            apply_repository_update(self.clone, status)
        self.assertEqual(
            error.exception.message,
            localized_message("service.update.diverged"),
        )
        self.assertEqual(self.git(self.clone, "rev-parse", "HEAD"), head)

    def test_new_release_does_not_replace_the_release_already_confirmed(self):
        self.publish()
        status = inspect_update_repository(self.clone)
        self.publish("release successiva", "1.0.2")
        apply_repository_update(self.clone, status)
        self.assertEqual(self.git(self.clone, "rev-parse", "HEAD"), status["target"])
        self.assertNotEqual(
            self.git(self.clone, "rev-parse", "HEAD"),
            self.git(self.author, "rev-parse", "HEAD"),
        )

    def test_moved_tag_is_rejected_before_checkout_changes(self):
        self.publish()
        status = inspect_update_repository(self.clone)
        self.git(self.author, "tag", "-f", "v1.0.1", "v1.0.0")
        self.git(self.author, "push", "--force", "origin", "v1.0.1")
        head = self.git(self.clone, "rev-parse", "HEAD")
        with self.assertRaises(RuntimeError) as error:
            apply_repository_update(self.clone, status)
        self.assertEqual(
            error.exception.message,
            localized_message("service.update.tagChanged"),
        )
        self.assertEqual(self.git(self.clone, "rev-parse", "HEAD"), head)

    def test_tag_moving_between_ls_remote_and_fetch_is_rejected(self):
        self.publish()
        status = inspect_update_repository(self.clone)
        head = self.git(self.clone, "rev-parse", "HEAD")
        original_update_git = update_git
        moved = False

        def move_tag_before_fetch(directory, *arguments):
            nonlocal moved
            if arguments == ("fetch", "--no-tags", "origin", "refs/tags/v1.0.1") and not moved:
                moved = True
                self.git(self.author, "tag", "-f", "v1.0.1", "v1.0.0")
                self.git(self.author, "push", "--force", "origin", "v1.0.1")
            return original_update_git(directory, *arguments)

        with patch("service_updates.update_git", side_effect=move_tag_before_fetch):
            with self.assertRaises(RuntimeError) as error:
                apply_repository_update(self.clone, status)
        self.assertTrue(moved)
        self.assertEqual(
            error.exception.message,
            localized_message("service.update.tagChanged"),
        )
        self.assertEqual(self.git(self.clone, "rev-parse", "HEAD"), head)

    def test_removed_release_is_rejected_without_fetching_a_newer_release(self):
        self.publish()
        status = inspect_update_repository(self.clone)
        self.releases = self.releases[1:]
        head = self.git(self.clone, "rev-parse", "HEAD")
        with self.assertRaises(RuntimeError) as error:
            apply_repository_update(self.clone, status)
        self.assertEqual(
            error.exception.message,
            localized_message("service.update.releaseChanged"),
        )
        self.assertEqual(self.git(self.clone, "rev-parse", "HEAD"), head)

    def test_annotated_tag_and_numeric_semver_order_are_resolved(self):
        self.publish("ten", "1.10.0", annotated=True)
        self.publish("nine", "1.9.0")
        status = inspect_update_repository(self.clone)
        self.assertEqual(status["tag"], "v1.10.0")
        self.assertEqual(
            status["target"],
            self.git(self.author, "rev-parse", "v1.10.0^{commit}"),
        )

    def test_drafts_prereleases_and_tags_without_releases_are_ignored(self):
        self.git(self.author, "tag", "v9.0.0")
        self.git(self.author, "push", "origin", "v9.0.0")
        self.releases.extend([
            self.release(4, "v9.1.0", "bozza", draft=True),
            self.release(5, "v9.2.0-rc.1", "prerelease", prerelease=True),
        ])
        status = inspect_update_repository(self.clone)
        self.assertEqual(status["version"], "1.0.0")
        self.assertFalse(status["available"])
        self.releases = self.releases[1:]
        status = inspect_update_repository(self.clone)
        self.assertEqual(status["state"], "no_release")
        self.assertFalse(status["available"])
        self.assertIsNone(status["target"])

    def test_personal_branch_and_detached_head_can_advance_without_upstream(self):
        self.git(self.clone, "checkout", "-b", "personal")
        self.publish()
        status = inspect_update_repository(self.clone)
        self.assertEqual(status["branch"], "personal")
        apply_repository_update(self.clone, status)
        self.assertEqual(self.git(self.clone, "branch", "--show-current"), "personal")

        self.git(self.clone, "checkout", "--detach")
        self.publish("release successiva", "1.0.2")
        status = inspect_update_repository(self.clone)
        self.assertIsNone(status["branch"])
        apply_repository_update(self.clone, status)
        self.assertEqual(self.git(self.clone, "branch", "--show-current"), "")
        self.assertEqual(self.git(self.clone, "rev-parse", "HEAD"), status["target"])

    def test_commit_ahead_of_latest_release_is_never_downgraded(self):
        self.commit(self.author, "commit intermedio")
        self.git(self.author, "push", "origin", "main")
        self.git(self.clone, "pull", "--ff-only", "origin", "main")
        intermediate = self.git(self.clone, "rev-parse", "HEAD")
        status = inspect_update_repository(self.clone)
        self.assertEqual(status["state"], "up_to_date")
        self.assertFalse(status["available"])
        self.publish()
        status = inspect_update_repository(self.clone)
        self.assertEqual(status["state"], "available")
        self.assertTrue(status["available"])
        self.assertEqual(
            self.git(self.clone, "rev-parse", "HEAD"),
            intermediate,
        )

    def test_origin_must_be_a_github_repository(self):
        with self.assertRaises(RuntimeError):
            github_repository_from_url("https://example.com/example-owner/bureau.git")
        with self.assertRaises(RuntimeError):
            github_repository_from_url("https://user:secret@github.com/owner/repo.git")
        self.assertEqual(
            github_repository_from_url("git@github.com:example-owner/bureau.git"),
            "example-owner/bureau",
        )
        self.assertEqual(
            github_repository_from_url("ssh://git@github.com/example-owner/bureau.git"),
            "example-owner/bureau",
        )

    def test_release_api_is_paginated_and_repository_identity_is_checked(self):
        pages = [
            (
                {"full_name": "example-owner/bureau"},
                "",
            ),
            (
                [self.release(1, "v1.0.0", "prima")],
                '<https://api.github.com/repos/example-owner/bureau/releases?page=2>; rel="next"',
            ),
            ([self.release(2, "v1.1.0", "seconda")], ""),
        ]
        with patch("service_updates._github_json", side_effect=pages) as get_json:
            releases = read_github_releases(
                self.clone, "example-owner/bureau",
            )
        self.assertEqual([item["id"] for item in releases], [1, 2])
        self.assertEqual(get_json.call_count, 3)

        with patch("service_updates._github_json", return_value=(
            {"full_name": "alterbang/bureau"}, "",
        )):
            with self.assertRaises(RuntimeError) as error:
                read_github_releases(self.clone, "example-owner/bureau")
        self.assertEqual(
            error.exception.message,
            localized_message("service.update.githubIdentityMismatch"),
        )

    def test_private_api_access_falls_back_to_authenticated_gh_without_token_output(self):
        denied = HTTPError("https://api.github.com/repos/example-owner/bureau", 404, "not found", {}, None)
        with patch("service_updates.urlopen", side_effect=denied), patch(
            "service_updates._gh_api", return_value={"full_name": "example-owner/bureau"},
        ) as gh:
            from service_updates import _github_json
            result, _ = _github_json(
                self.clone, "https://api.github.com/repos/example-owner/bureau",
            )
        self.assertEqual(result["full_name"], "example-owner/bureau")
        gh.assert_called_once()

    def test_private_api_paginated_output_without_slurp(self):
        from service_updates import _gh_api
        url = "https://api.github.com/repos/example-owner/bureau/releases?per_page=100&page=1"
        with patch("service_updates.run_update_command", return_value='[{"id": 1}]\n[{"id": 2}]') as run:
            self.assertEqual(_gh_api(self.clone, url, paginate=True), [{"id": 1}, {"id": 2}])
        self.assertEqual(run.call_args.args[1], [
            "gh", "api", "--paginate", "repos/example-owner/bureau/releases?per_page=100&page=1",
        ])
        for output in ("", "[]\n{}", "[]\nnot-json"):
            with self.subTest(output=output), patch("service_updates.run_update_command", return_value=output):
                with self.assertRaises(RuntimeError):
                    _gh_api(self.clone, url, paginate=True)

    def test_private_api_preserves_localized_command_failure(self):
        from service_updates import _gh_api
        failure = LocalizedRuntimeError(
            "service.update.commandFailed", {"command": "gh", "detail": "unknown flag"},
        )
        with patch("service_updates.run_update_command", side_effect=failure):
            with self.assertRaises(RuntimeError) as error:
                _gh_api(self.clone, "https://api.github.com/repos/example-owner/bureau")
        self.assertEqual(error.exception.message, localized_message(
            "service.update.githubAccessFailed", {"detail": failure.message},
        ))

    def test_api_timeout_is_an_explicit_failure(self):
        from service_updates import _github_json
        with patch("service_updates.urlopen", side_effect=TimeoutError("timeout")):
            with self.assertRaises(RuntimeError) as error:
                _github_json(
                    self.clone, "https://api.github.com/repos/example-owner/bureau",
                )
        self.assertEqual(
            error.exception.message["$bureau_message"],
            "service.update.githubApiFailed",
        )

    def test_missing_private_repository_credentials_remain_an_explicit_error(self):
        denied = HTTPError("https://api.github.com/repos/example-owner/bureau", 404, "not found", {}, None)
        with patch("service_updates.urlopen", side_effect=denied), patch(
            "service_updates.run_update_command",
            side_effect=RuntimeError("gh authentication is unavailable"),
        ):
            from service_updates import _github_json
            with self.assertRaises(RuntimeError) as error:
                _github_json(
                    self.clone, "https://api.github.com/repos/example-owner/bureau",
                )
        self.assertEqual(
            error.exception.message["$bureau_message"],
            "service.update.githubAccessFailed",
        )

    def test_manual_cli_applies_the_confirmed_release_and_skips_on_cancel(self):
        proposal = {
            "repository": "example-owner/bureau", "branch": "main",
            "head": "a" * 40, "release_id": 5, "tag": "v1.2.0",
            "version": "1.2.0", "target": "b" * 40, "notes": "Note",
            "available": True, "blocked": None, "state": "available",
        }
        with patch.object(update_release, "inspect_update_repository", return_value=proposal), \
                patch.object(update_release, "apply_repository_update") as apply, \
                patch.object(update_release, "_update_dependencies") as install, \
                patch("builtins.input", return_value="yes"):
            self.assertEqual(update_release.main(), 0)
        apply.assert_called_once_with(update_release.ROOT, proposal)
        install.assert_called_once_with()

        with patch.object(update_release, "inspect_update_repository", return_value=proposal), \
                patch.object(update_release, "apply_repository_update") as apply, \
                patch.object(update_release, "_update_dependencies") as install, \
                patch("builtins.input", return_value="no"):
            self.assertEqual(update_release.main(), 2)
        apply.assert_not_called()
        install.assert_not_called()

    def test_manual_update_preserves_selective_provider_dependencies(self):
        def installed(name):
            if name != "claude-agent-sdk":
                raise update_release.PackageNotFoundError(name)

        with patch.object(update_release, "distribution", side_effect=installed), \
                patch.object(update_release, "run_update_command") as run:
            update_release._update_dependencies()
        _, command, _ = run.call_args.args
        self.assertEqual(
            command[command.index("install") + 1:],
            [
                "-r", str(update_release.ROOT / "requirements/base.txt"),
                "-r", str(update_release.ROOT / "requirements/claude.txt"),
                "-c", str(update_release.ROOT / "constraints.txt"),
            ],
        )

    def test_missing_remote_and_repository_root_fail_explicitly(self):
        self.git(self.clone, "remote", "set-url", "origin", str(self.remote / "missing"))
        with self.assertRaises(RuntimeError):
            inspect_update_repository(self.clone)

    def test_command_timeout_and_failure_are_explicit_and_noninteractive(self):
        with patch("service_updates.subprocess.run", side_effect=subprocess.TimeoutExpired("git", 60)):
            with self.assertRaises(RuntimeError):
                run_update_command(self.clone, ["git", "fetch"], 60)
        with patch("service_updates.subprocess.run", return_value=subprocess.CompletedProcess(
                [], 1, "", "errore remoto")) as run:
            with self.assertRaises(RuntimeError) as error:
                run_update_command(self.clone, ["git", "fetch"], 60)
            self.assertEqual(error.exception.message, localized_message(
                "service.update.commandFailed", {"command": "git", "detail": "errore remoto"},
            ))
        self.assertEqual(run.call_args.kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(run.call_args.kwargs["env"]["GH_PROMPT_DISABLED"], "1")


class ServiceUpdateApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        self.install_service()
        self.backend.COMPONENTS["bureau.jobs"].clear_direct_streams()
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("DELETE FROM chat_jobs")
            db.execute("DELETE FROM chat_queue")
            db.execute("DELETE FROM chat_rewind_operations")
            db.commit()
        self.info = {
            "repository": "example-owner/bureau", "branch": "main",
            "head": "a" * 40, "release_id": 42, "tag": "v1.0.1",
            "version": "1.0.1", "target": "b" * 40,
            "notes": "novita", "available": True, "blocked": None,
            "state": "available",
        }

    def prime(self):
        self.service.update_cache = {**self.info, "checked_at": time.time()}

    def test_cached_update_block_follows_language_without_changing_precondition(self):
        self.prime()
        self.service.update_cache["blocked"] = localized_message("service.update.localChanges")
        english = self.client.get("/api/service/update").json()
        refused = self.post()
        self.assertIn("local changes", english["blocked"])
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(refused.json()["error"], english["blocked"])
        self.addCleanup(self.client.put, "/api/language", json={"language": "en"})
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.get("/api/service/update").json()
        self.assertIn("modifiche locali", italian["blocked"])
        self.assertEqual(
            self.service.update_cache["blocked"], localized_message("service.update.localChanges"),
        )

    def install_service(self, **overrides):
        dependencies = {
            "directory": self.backend.SERVICE_DIRECTORY,
            "python_executable": self.backend.sys.executable,
            "logger": self.backend.LOGGER,
            "activity_error": self.backend.service_activity_error,
            "instance_id": self.backend.SERVICE_INSTANCE_ID,
            "revision": self.backend.SERVICE_REVISION,
            "platform_name": "systemd",
            "environment": os.environ,
            "process_exists": self.backend.process_exists,
            "stop_process": self.backend.stop_sdk_and_exit,
            "inspect_repository": inspect_update_repository,
            "apply_update": apply_repository_update,
            "run_command": run_update_command,
            "run_process": lambda *_args, **_kwargs: subprocess.CompletedProcess(
                [], 0, f"MainPID={os.getpid()}\nRestart=on-failure\n", ""
            ),
            "thread_factory": threading.Thread,
            "timer_factory": threading.Timer,
            "current_pid": os.getpid(),
            "clock": time.time,
        }
        dependencies.update(overrides)
        self.service = ServiceControlService(**dependencies)
        self.backend.COMPONENTS["bureau.service_control"] = self.service
        return self.service

    def post(self, **kwargs):
        return self.client.post(
            "/api/service/update", json={
                key: self.info[key] for key in (
                    "repository", "branch", "head", "release_id", "tag",
                    "version", "target",
                )
            },
            headers={"X-Bureau-Request": "1"}, **kwargs,
        )

    def test_authentication_and_cross_site_protection(self):
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.get("/api/service/update").status_code, 401)
        self.assertEqual(anonymous.post("/api/service/update").status_code, 401)
        self.assertEqual(self.client.post(
            "/api/service/update", json={}, headers={"X-Bureau-Request": ""},
        ).status_code, 403)
        self.assertEqual(self.client.post("/api/service/update", json={}, headers={
            "X-Bureau-Request": "1", "Origin": "https://external.invalid",
        }).status_code, 403)

    def test_same_host_origin_with_different_scheme_is_allowed(self):
        thread_factory = Mock()
        self.install_service(thread_factory=thread_factory)
        self.prime()
        response = self.client.post(
            "/api/service/update",
            json={
                key: self.info[key] for key in (
                    "repository", "branch", "head", "release_id", "tag",
                    "version", "target",
                )
            },
            headers={
                "X-Bureau-Request": "1",
                "Origin": "http://bureau.example",
            },
        )
        self.assertEqual(response.status_code, 202)

    def test_previous_protection_header_is_rejected(self):
        response = self.client.post(
            "/api/service/update", json={},
            headers={"X-Bureau-Request": "", "X-Webchat-Request": "1"},
        )
        self.assertEqual(response.status_code, 403)

    def test_checks_are_cached_and_refresh_is_explicit(self):
        inspect = Mock(return_value=self.info)
        self.install_service(inspect_repository=inspect)
        first = self.client.get("/api/service/update")
        self.assertEqual(first.status_code, 200)
        self.assertTrue(first.json()["available"])
        self.assertEqual(first.headers["Cache-Control"], "private, no-store")
        self.client.get("/api/service/update")
        inspect.assert_called_once()
        self.client.get("/api/service/update?refresh=1")
        self.assertEqual(inspect.call_count, 2)
        self.service.update_cache["checked_at"] -= 601
        self.client.get("/api/service/update")
        self.assertEqual(inspect.call_count, 3)

    def test_network_errors_are_not_reported_as_up_to_date(self):
        self.install_service(
            inspect_repository=Mock(side_effect=RuntimeError("rete assente"))
        )
        self.prime()
        result = self.client.get("/api/service/update?refresh=1")
        self.assertEqual(result.status_code, 503)
        self.assertIn("rete assente", result.json()["error"])
        self.assertFalse(result.json()["available"])
        self.assertEqual(self.client.get("/api/service/update").status_code, 503)
        self.assertEqual(self.post().status_code, 409)

    def test_requires_matching_confirmation_and_clean_repository(self):
        self.assertEqual(self.post().status_code, 409)
        self.prime()
        self.service.update_cache["target"] = "c" * 40
        self.assertEqual(self.post().status_code, 409)
        self.prime()
        self.service.update_cache["blocked"] = "modifiche locali"
        self.assertEqual(self.post().status_code, 409)

    def test_confirmation_must_match_the_release_identity_and_revision(self):
        for key in ("repository", "branch", "head", "release_id", "tag", "version", "target"):
            with self.subTest(key=key):
                self.prime()
                data = {
                    field: self.info[field] for field in (
                        "repository", "branch", "head", "release_id",
                        "tag", "version", "target",
                    )
                }
                data[key] = "changed"
                response = self.client.post(
                    "/api/service/update", json=data,
                    headers={"X-Bureau-Request": "1"},
                )
                self.assertEqual(response.status_code, 409)
                self.assertFalse(self.service.restarting)

    def test_requires_supervised_restart(self):
        self.prime()
        thread_factory = Mock()
        self.install_service(
            thread_factory=thread_factory,
            run_process=lambda *_args, **_kwargs: subprocess.CompletedProcess(
                [], 0, "MainPID=0\nRestart=on-failure\n", ""
            ),
        )
        self.prime()
        result = self.post()
        self.assertEqual(result.status_code, 503)
        thread_factory.assert_not_called()
        self.assertFalse(self.service.restarting)

    def test_starts_once_and_blocks_new_mutations_and_jobs(self):
        self.prime()
        thread_factory = Mock()
        self.install_service(thread_factory=thread_factory)
        self.prime()
        self.assertEqual(self.post().status_code, 202)
        thread_factory.return_value.start.assert_called_once()
        self.assertEqual(self.post().status_code, 409)
        self.assertEqual(self.client.get("/api/service/update").json()["phase"], "checking")
        self.assertEqual(self.client.post("/api/chat/stream", data={"message": "ciao"}).status_code, 503)
        self.assertEqual(self.client.delete("/api/chats/invalid").status_code, 503)
        self.assertEqual(self.service.active_mutations, 0)
        with self.backend.DATABASE_SCOPE.open():
            result = self.backend.start_chat_job({}, str(uuid.uuid4()), lambda: [])
            self.assertEqual(result[1], 503)

    def test_active_stream_and_inflight_mutation_block_update(self):
        self.prime()
        self.backend.COMPONENTS["bureau.jobs"].add_direct_stream("stream")
        self.assertEqual(self.post().status_code, 409)
        self.backend.COMPONENTS["bureau.jobs"].clear_direct_streams()
        self.service.active_mutations = 1
        self.assertEqual(self.post().status_code, 409)
        self.service.active_mutations = 0

    def test_queue_and_unreconciled_rewind_block_update(self):
        self.prime()
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO chat_queue (id, chat_id, content, request_json, status, "
                "owner_pid, created_at, updated_at) VALUES (?, ?, 'test', '{}', "
                "'queued', ?, ?, ?)",
                (str(uuid.uuid4()), str(uuid.uuid4()), os.getpid(), time.time(), time.time()),
            )
            db.commit()
        self.assertEqual(self.post().status_code, 409)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("DELETE FROM chat_queue")
            db.execute(
                "INSERT INTO chat_rewind_operations (request_id, chat_id, event_id, mode, "
                "revision, payload_hash, status, owner_pid, created_at, updated_at) "
                "VALUES (?, ?, ?, 'conversation-only', 'revision', 'hash', 'uncertain', ?, ?, ?)",
                (str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4()),
                 os.getpid(), time.time(), time.time()),
            )
            db.commit()
        self.assertEqual(self.post().status_code, 409)

    def test_active_update_keeps_confirmed_target_if_a_check_finishes_late(self):
        self.prime()
        self.install_service(thread_factory=Mock())
        self.prime()
        self.assertEqual(self.post().status_code, 202)
        self.service.update_cache = {**self.info, "target": "c" * 40}
        result = self.client.get("/api/service/update")
        self.assertEqual(result.json()["target"], self.info["target"])
        self.assertEqual(result.json()["phase"], "checking")

    def test_background_update_is_pollable_and_disconnection_does_not_cancel_it(self):
        entered = threading.Event()
        finish = threading.Event()
        restarted = threading.Event()

        def install(*_arguments):
            entered.set()
            if not finish.wait(10):
                raise RuntimeError("test scaduto")

        timer = Mock()
        timer.start.side_effect = restarted.set
        self.install_service(
            apply_update=Mock(),
            run_command=install,
            timer_factory=Mock(return_value=timer),
        )
        self.prime()
        try:
            response = self.post()
            self.assertEqual(response.status_code, 202)
            response.close()
            self.assertTrue(entered.wait(5))
            another = isolated_env.test_client(self.backend)
            isolated_env.login(another)
            status = another.get("/api/service/update")
            self.assertEqual(status.json()["phase"], "dependencies")
            self.assertEqual(status.json()["target"], self.info["target"])
            self.assertEqual(self.post().status_code, 409)
        finally:
            finish.set()
            self.assertTrue(restarted.wait(5))
        self.assertEqual(self.client.get("/api/service/update").json()["phase"], "restarting")

    def test_running_job_blocks_update_for_all_runners(self):
        self.prime()
        for runner, generation in (
            ("sdk", self.backend.sdk_manager.generation),
            ("claude", self.backend.claude_manager.generation),
            ("codex", self.backend.codex_manager.generation),
            ("studio", None),
        ):
            with self.subTest(runner=runner):
                with self.backend.DATABASE_SCOPE.open():
                    db = self.backend.get_db()
                    db.execute("DELETE FROM chat_jobs")
                    db.execute(
                        "INSERT INTO chat_jobs "
                        "(id, chat_id, status, owner_pid, runner, runtime_generation) "
                        "VALUES (?, ?, 'running', ?, ?, ?)",
                        (str(uuid.uuid4()), str(uuid.uuid4()), os.getpid(), runner, generation),
                    )
                    db.commit()
                thread_factory = Mock()
                self.install_service(thread_factory=thread_factory)
                self.prime()
                result = self.post()
                self.assertEqual(result.status_code, 409)
                self.assertEqual(
                    result.json()["error"],
                    "Wait for Bureau jobs to finish before continuing",
                )
                thread_factory.assert_not_called()

    def test_native_cli_session_does_not_block_update(self):
        self.prime()
        folder = self.backend.SESSION_STATE_DIR / str(uuid.uuid4())
        folder.mkdir(parents=True)
        marker = folder / f"inuse.{os.getpid()}.lock"
        marker.touch()
        self.addCleanup(marker.unlink, missing_ok=True)
        self.assertTrue(self.backend.session_is_running(folder))
        thread_factory = Mock()
        self.install_service(thread_factory=thread_factory)
        self.prime()
        result = self.post()
        self.assertEqual(result.status_code, 202)
        thread_factory.return_value.start.assert_called_once()
        self.assertTrue(marker.exists())

    def test_worker_updates_dependencies_using_service_python_then_restarts(self):
        steps = []
        timer = Mock()
        timer.start.side_effect = lambda: steps.append("restart")
        apply_update = Mock(side_effect=lambda *a: steps.append("git"))
        run_command = Mock(side_effect=lambda *a: steps.append("pip"))
        self.install_service(
            apply_update=apply_update, run_command=run_command,
            timer_factory=Mock(return_value=timer),
        )
        self.service.restarting = True
        self.service.run_update(self.info)
        self.assertEqual(steps, ["git", "pip", "restart"])
        self.assertEqual(
            run_command.call_args.args[1][:4],
            [self.backend.sys.executable, "-m", "pip", "install"],
        )
        self.assertEqual(
            run_command.call_args.args[1][-2:],
            ["-c", str(Path(self.backend.SERVICE_DIRECTORY) / "constraints.txt")],
        )
        self.assertEqual(self.client.get("/api/service/update").json()["phase"], "restarting")
        self.assertTrue(self.service.restarting)

    def test_worker_installs_only_selected_requirement_files_as_separate_arguments(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "Bureau with spaces"
            requirements = directory / "requirements"
            requirements.mkdir(parents=True)
            (requirements / "base.txt").write_text("fastapi\n")
            (requirements / "claude.txt").write_text("claude-agent-sdk\n")
            (directory / "constraints.txt").write_text("# constraints\n")
            run_command = Mock()
            self.install_service(
                directory=directory,
                python_executable=str(directory / "venv with spaces" / "python"),
                apply_update=Mock(),
                run_command=run_command,
                requirements_files=lambda: [
                    "requirements/base.txt", "requirements/claude.txt",
                ],
                timer_factory=Mock(),
            )
            self.service.restarting = True
            self.service.run_update(self.info)

        arguments = run_command.call_args.args[1]
        self.assertIn(str(directory / "venv with spaces" / "python"), arguments)
        self.assertEqual(arguments.count("-r"), 2)
        self.assertIn(str(directory / "requirements" / "base.txt"), arguments)
        self.assertIn(str(directory / "requirements" / "claude.txt"), arguments)
        self.assertEqual(
            arguments[-2:], ["-c", str(directory / "constraints.txt")],
        )

    def test_worker_reports_missing_constraints_without_installing_or_restarting(self):
        with tempfile.TemporaryDirectory() as temporary:
            pip = Mock()
            self.install_service(
                directory=Path(temporary), apply_update=Mock(), run_command=pip,
                timer_factory=Mock(),
            )
            self.service.restarting = True
            self.service.run_update(self.info)
        pip.assert_not_called()
        status = self.client.get("/api/service/update")
        self.assertEqual(status.status_code, 500)
        self.assertIn("constraints.txt is missing", status.json()["error"])
        self.assertFalse(self.service.restarting)

    def test_worker_failures_report_partial_update_and_never_restart(self):
        for stage in ("git", "pip", "restart"):
            apply_update = Mock(
                side_effect=RuntimeError("git fallito") if stage == "git" else None
            )
            pip = Mock(
                side_effect=RuntimeError("pip fallito") if stage == "pip" else None
            )
            timer = Mock()
            if stage == "restart":
                timer.start.side_effect = RuntimeError("timer fallito")
            self.install_service(
                apply_update=apply_update, run_command=pip,
                timer_factory=Mock(return_value=timer),
            )
            self.service.restarting = True
            self.prime()
            self.service.run_update(self.info)
            data = self.client.get("/api/service/update").json()
            self.assertEqual(data["phase"], "failed")
            self.assertEqual(self.client.get("/api/service/update").status_code, 500)
            self.assertIn("no automatic rollback", data["error"])
            self.assertFalse(self.service.restarting)
            if stage == "git":
                pip.assert_not_called()
            self.assertEqual(self.post().status_code, 409)
            self.assertEqual(self.client.post("/api/chat/stream", data={"message": "ciao"}).status_code, 503)

    def test_failed_final_precondition_allows_new_check_without_restart(self):
        pip = Mock()
        timer_factory = Mock()
        inspect = Mock(return_value=self.info)
        self.install_service(
            apply_update=Mock(side_effect=UpdatePreconditionError("commit cambiato")),
            run_command=pip, inspect_repository=inspect, timer_factory=timer_factory,
        )
        self.service.restarting = True
        self.prime()
        self.service.run_update(self.info)
        pip.assert_not_called()
        timer_factory.assert_not_called()
        self.assertFalse(self.service.restarting)
        self.assertEqual(self.service.update_state["phase"], "idle")
        self.assertEqual(self.client.get("/api/service/update").status_code, 503)
        self.assertEqual(self.client.get("/api/service/update?refresh=1").status_code, 200)
        self.assertEqual(self.client.post("/api/chat/stream", data={}).status_code, 400)

    def test_thread_start_failure_does_not_leave_service_blocked(self):
        self.prime()
        thread_factory = Mock()
        thread_factory.return_value.start.side_effect = RuntimeError("thread non disponibile")
        self.install_service(thread_factory=thread_factory)
        self.prime()
        self.assertEqual(self.post().status_code, 500)
        self.assertFalse(self.service.restarting)


if __name__ == "__main__":
    unittest.main()
