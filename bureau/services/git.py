import json
import re
import subprocess
import threading
from pathlib import Path
from urllib.parse import urlparse

from bureau.core.operation_lock import OperationLock
from bureau.core.service_result import LocalizedError, localized_message
from bureau.services.git_release import normalize_release_version, release_command


class GitHubAuthError(RuntimeError):
    pass


class LocalizedGitHubAuthError(LocalizedError, GitHubAuthError):
    pass


class GitService:
    def __init__(
        self, *, run_process, environment, logger, read_session_metadata,
        provider_registry, refresh_job, generate_commit_message,
        build_commit_prompt, build_commit_diff_context, generate_release_notes, build_release_prompt,
        build_commit_revision_prompt, build_release_revision_prompt,
        load_default_user, valid_session_id,
        supports_git, async_host,
    ):
        self.run_process = run_process
        self.environment = environment
        self.logger = logger
        self.read_session_metadata = read_session_metadata
        self.provider_registry = provider_registry
        self.refresh_job = refresh_job
        self.generate_commit_message = generate_commit_message
        self.build_commit_prompt = build_commit_prompt
        self.build_commit_diff_context = build_commit_diff_context
        self.generate_release_notes = generate_release_notes
        self.build_release_prompt = build_release_prompt
        self.build_commit_revision_prompt = build_commit_revision_prompt
        self.build_release_revision_prompt = build_release_revision_prompt
        self.load_default_user = load_default_user
        self.valid_session_id = valid_session_id
        self.supports_git = supports_git
        self.async_host = async_host
        self.github_auth_lock = threading.Lock()
        self._repository_locks_lock = threading.Lock()
        self._repository_locks = {}

    @staticmethod
    def _response(body, status=200):
        return body, status

    def repository_operation_key(self, directory):
        current = Path(directory or Path.cwd()).expanduser().resolve()
        for parent in (current, *current.parents):
            if (parent / ".git").exists():
                return str(parent)
        return str(current)

    def repository_operation_lock(self, key):
        with self._repository_locks_lock:
            if key not in self._repository_locks:
                self._repository_locks[key] = OperationLock(self.async_host)
            return self._repository_locks[key]

    def chat_working_directory(self, db, chat_id, session_state_dir):
        row = db.execute(
            "SELECT working_directory FROM chats WHERE id = ?", (chat_id,)
        ).fetchone()
        configured = row["working_directory"] if row else None
        if configured:
            return configured
        session_dir = Path(session_state_dir) / chat_id
        metadata = (
            self.read_session_metadata(session_dir) if session_dir.is_dir() else {}
        )
        return metadata.get("cwd") or str(Path.cwd())

    def active_rewind_in_repository(
        self, db, repository_key, session_state_dir, exclude_chat=None,
    ):
        rows = db.execute(
            "SELECT r.chat_id FROM chat_rewind_operations r "
            "WHERE r.mode = 'conversation-and-files' "
            "AND r.status IN ('prepared', 'running', 'uncertain')"
        ).fetchall()
        return any(
            row["chat_id"] != exclude_chat
            and self.repository_operation_key(
                self.chat_working_directory(db, row["chat_id"], session_state_dir)
            ) == repository_key
            for row in rows
        )

    def switch_repository_github_account(
        self, repo_root, default_user="", *, for_pull=False,
    ):
        def read_git(*arguments, optional=False):
            try:
                result = self.run_process(
                    ["git", *arguments], cwd=repo_root, capture_output=True,
                    text=True, encoding="utf-8", timeout=5,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise LocalizedGitHubAuthError("api.git.auth.remoteUnavailable") from exc
            if optional and result.returncode == 1:
                return ""
            if result.returncode != 0:
                raise LocalizedGitHubAuthError("api.git.auth.remoteUnavailable")
            return result.stdout.strip()

        remotes = read_git("remote").splitlines()
        if not remotes:
            return None
        branch = read_git("symbolic-ref", "--quiet", "--short", "HEAD", optional=True)
        if for_pull:
            remote = (
                read_git("config", "--get", f"branch.{branch}.remote", optional=True)
                if branch else ""
            ) or ("origin" if "origin" in remotes else remotes[0] if len(remotes) == 1 else "")
        else:
            remote = (
                (
                    read_git(
                        "config", "--get", f"branch.{branch}.pushRemote", optional=True
                    ) if branch else ""
                )
                or read_git("config", "--get", "remote.pushDefault", optional=True)
                or (
                    read_git("config", "--get", f"branch.{branch}.remote", optional=True)
                    if branch else ""
                )
                or ("origin" if "origin" in remotes else remotes[0] if len(remotes) == 1 else "")
            )
        if remote == ".":
            return None
        if not remote:
            raise LocalizedGitHubAuthError(
                "api.git.auth.ambiguousPull" if for_pull else "api.git.auth.ambiguousPush"
            )
        urls = read_git(
            "remote", "get-url", *(["--all"] if for_pull else ["--push", "--all"]), remote,
        ).splitlines()
        owners = {}
        for url in urls:
            scp = re.fullmatch(
                r"(?:[^/@:]+@)?github\.com:([^/]+)/[^/]+", url, re.IGNORECASE
            )
            if scp:
                owner = scp.group(1)
            else:
                try:
                    parsed = urlparse(url)
                    if parsed.hostname != "github.com":
                        continue
                    path = parsed.path.strip("/").split("/")
                except ValueError as exc:
                    raise LocalizedGitHubAuthError("api.git.auth.invalidRemoteUrl") from exc
                if len(path) != 2 or not path[1]:
                    raise LocalizedGitHubAuthError("api.git.auth.invalidRepositoryUrl")
                owner = path[0]
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", owner):
                raise LocalizedGitHubAuthError("api.git.auth.invalidOwner")
            owners.setdefault(owner.lower(), owner)
        if not owners:
            return None
        if len(owners) != 1:
            raise LocalizedGitHubAuthError("api.git.auth.multipleOwners")
        owner = next(iter(owners.values()))
        if self.environment.get("GH_TOKEN") or self.environment.get("GITHUB_TOKEN"):
            raise LocalizedGitHubAuthError("api.git.auth.environmentToken")

        def switch(user):
            try:
                return self.run_process(
                    ["gh", "auth", "switch", "--hostname", "github.com", "--user", user],
                    cwd=repo_root, capture_output=True, text=True, encoding="utf-8",
                    timeout=15,
                    env={**self.environment, "GH_PROMPT_DISABLED": "1"},
                )
            except (OSError, subprocess.SubprocessError) as exc:
                raise LocalizedGitHubAuthError("api.git.auth.switchUnavailable") from exc

        selected = owner
        switched = switch(owner)
        missing_account = (
            switched.stderr.strip() == f"not logged in to github.com account {owner}"
        )
        if switched.returncode != 0 and missing_account and default_user:
            selected = default_user
            switched = switch(selected)
        if switched.returncode != 0:
            raise LocalizedGitHubAuthError(
                "api.git.auth.switchFailed", {"selected": selected},
            )
        return localized_message(
            "api.git.auth.selectedFallback" if selected != owner else "api.git.auth.selected",
            {"selected": selected, "remote": remote, **(
                {"owner": owner} if selected != owner else {}
            )},
        )

    def _provider_label(self, provider_id):
        definition = self.provider_registry.definition(provider_id)
        return definition.label if definition else str(provider_id or "Bureau")

    def _working_in_repository(self, provider_id):
        return self._response({
            "error": localized_message(
                "api.git.providerWorkingInRepository",
                {"provider": self._provider_label(provider_id)},
            ),
        }, 409)

    def _is_in_repository(self, directory, repo_root):
        try:
            result = self.run_process(
                ["git", "rev-parse", "--show-toplevel"],
                cwd=Path(directory).expanduser().resolve(strict=True),
                capture_output=True, text=True, encoding="utf-8", timeout=5,
            )
            return (
                result.returncode == 0
                and Path(result.stdout.strip()).resolve() == repo_root
            )
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            return False

    def _repository_safety_error(self, db, repo_root, session_state_dir, chat_provider):
        active_jobs = db.execute(
            "SELECT id, chat_id FROM chat_jobs WHERE status = 'running'"
        ).fetchall()
        for active_job in active_jobs:
            refreshed = self.refresh_job(active_job["id"])
            if not refreshed or refreshed["status"] != "running":
                continue
            active_chat = db.execute(
                "SELECT working_directory, provider FROM chats WHERE id = ?",
                (active_job["chat_id"],),
            ).fetchone()
            active_metadata = Path(session_state_dir) / active_job["chat_id"]
            active_metadata_cwd = (
                self.read_session_metadata(active_metadata).get("cwd")
                if active_metadata.is_dir() else None
            )
            active_cwd = (
                (active_chat["working_directory"] if active_chat else None)
                or active_metadata_cwd or Path.cwd()
            )
            if self._is_in_repository(active_cwd, repo_root):
                return self._working_in_repository(
                    active_chat["provider"] if active_chat else None
                )

        for provider_id in self.provider_registry.ids():
            module = self.provider_registry.module(provider_id)
            if module is None or not module.supports_operation("active_directories"):
                continue
            try:
                directories = module.active_directories()
            except OSError as exc:
                self.logger.error(
                    "Impossibile verificare sessioni attive %s per /git: %s", provider_id, exc
                )
                # Only the chat's own provider may block it: others stay independent.
                if provider_id != self.provider_registry.canonical_id(chat_provider):
                    continue
                return self._response({
                    "error": localized_message(
                        "api.git.activeJobsUnavailable",
                        {"provider": self._provider_label(provider_id)},
                    ),
                }, 503)
            if any(self._is_in_repository(path, repo_root) for path in directories):
                return self._working_in_repository(provider_id)

        try:
            status = self.run_process(
                ["git", "status", "--porcelain", "--untracked-files=all"],
                cwd=repo_root, capture_output=True, text=True, encoding="utf-8",
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            self.logger.error(
                "Impossibile verificare modifiche non salvate per /git: %s", exc
            )
            return self._response(
                {"error": localized_message("api.git.unsavedChangesCheckFailed")}, 503
            )
        if status.returncode != 0:
            return self._response(
                {"error": localized_message("api.git.unsavedChangesCheckFailed")}, 500
            )
        if status.stdout:
            return self._response({
                "error": localized_message("api.git.unsavedChangesPresent"),
            }, 409)
        return None

    def execute_command(self, data, text, selected_chat_id, db, session_state_dir):
        git_parts = text.strip().split(maxsplit=2)
        branch_name = None
        if len(git_parts) == 2 and git_parts[1] in {"pull", "push", "status", "branch"}:
            git_action, message = git_parts[1], None
        elif len(git_parts) == 3 and git_parts[1] == "branch":
            branch_match = re.fullmatch(r"(create|switch|delete)\s+(.+)", git_parts[2])
            if not branch_match:
                return self._response({
                    "error": localized_message("api.git.branchSyntax"),
                }, 400)
            git_action = f"branch_{branch_match.group(1)}"
            branch_name = branch_match.group(2).strip()
            message = None
        elif len(git_parts) == 2 and git_parts[1] == "commit":
            git_action, message = "commit", None
        elif len(git_parts) == 3 and git_parts[1] == "commit":
            git_action = "commit"
            message_match = re.fullmatch(r"/git\s+commit\s+(.+)", text.strip())
            message = message_match.group(1).strip() if message_match else ""
        elif len(git_parts) == 2 and git_parts[1] == "release":
            git_action, message = "release", None
        elif len(git_parts) == 3 and git_parts[1] == "release":
            git_action, message = "release", git_parts[2].strip()
        else:
            return self._response({
                "error": localized_message("api.git.syntax"),
            }, 400)
        if git_action == "commit" and message is not None and (
            not message or len(message) > 500 or "\x00" in message
        ):
            return self._response(
                {"error": localized_message("api.git.invalidCommitMessage")}, 400
            )
        if git_action == "release" and message is not None and (
            normalize_release_version(message) is None
        ):
            return self._response(
                {"error": localized_message("api.git.invalidReleaseVersion")}, 400
            )
        commit_scope = data.get("commit_scope")
        commit_confirmation = data.get("commit_confirmation")
        commit_revision = data.get("commit_revision")
        if git_action == "commit" and (
            (message is not None and (commit_confirmation is not None or commit_revision is not None))
            or (commit_revision is not None and (
                not isinstance(commit_revision, str) or not commit_revision.strip()
                or len(commit_revision) > 4000 or "\x00" in commit_revision
                or commit_confirmation is None
            ))
        ):
            return self._response(
                {"error": localized_message("api.git.commitRevisionInvalid")}, 400,
            )
        if git_action == "commit" and commit_scope is not None and (
            not isinstance(commit_scope, str) or commit_scope not in {"all", "staged"}
        ):
            return self._response(
                {"error": localized_message("api.git.invalidCommitScope")}, 400,
            )

        requested_chat_id = data.get("chat_id", selected_chat_id)
        if requested_chat_id is not None and (
            not self.valid_session_id(requested_chat_id)
            or requested_chat_id != selected_chat_id
        ):
            return self._response(
                {"error": localized_message("api.git.invalidChat")}, 400,
            )
        if not requested_chat_id:
            return self._response(
                {"error": localized_message("api.git.selectCopilotChat")}, 409,
            )
        chat = db.execute(
            "SELECT working_directory, provider FROM chats WHERE id = ?",
            (requested_chat_id,),
        ).fetchone()
        if not chat:
            return self._response(
                {"error": localized_message("api.chat.notFound")}, 404,
            )
        if not self.supports_git(chat["provider"]):
            return self._response(
                {"error": localized_message("api.git.studioUnsupported")}, 400,
            )
        session_dir = Path(session_state_dir) / requested_chat_id
        metadata_cwd = (
            self.read_session_metadata(session_dir).get("cwd")
            if session_dir.is_dir() else None
        )
        cwd = Path(chat["working_directory"] or metadata_cwd or Path.cwd()).expanduser()
        try:
            cwd = cwd.resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            return self._response(
                {"error": localized_message("api.git.chatDirectoryUnavailable")}, 400
            )
        if not cwd.is_dir():
            return self._response(
                {"error": localized_message("api.git.chatDirectoryUnavailable")}, 400
            )

        try:
            repo = self.run_process(
                ["git", "rev-parse", "--show-toplevel"], cwd=cwd,
                capture_output=True, text=True, encoding="utf-8", timeout=5,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            self.logger.error("Impossibile verificare il repository per /git: %s", exc)
            return self._response(
                {"error": localized_message("api.git.repositoryCheckFailed")}, 503
            )
        if repo.returncode != 0 and git_action == "branch":
            return self._response({
                "reply": localized_message("api.git.noRepository"),
                "branch": None,
                "cwd_name": cwd.name or str(cwd),
            })
        if repo.returncode != 0:
            return self._response(
                {"error": localized_message("api.git.notRepository")}, 409
            )
        repo_root = Path(repo.stdout.strip()).resolve()

        if git_action == "release":
            return release_command(
                self, repo_root, db, message, data.get("release_confirmation"),
                data.get("release_revision"),
            )

        def read_current_branch():
            result = self.run_process(
                ["git", "branch", "--show-current"], cwd=repo_root,
                capture_output=True, text=True, encoding="utf-8", timeout=5,
            )
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip()[:1000]
                return None, self._response({
                    "error": localized_message(
                        "api.git.branchReadFailed",
                        {"detail": f": {detail}" if detail else ""},
                    ),
                }, 500)
            return result.stdout.strip() or None, None

        def repository_safety_error():
            return self._repository_safety_error(
                db, repo_root, session_state_dir, chat["provider"],
            )

        if git_action == "branch":
            current_branch, error = read_current_branch()
            if error:
                return error
            try:
                status = self.run_process(
                    ["git", "status", "--porcelain", "--untracked-files=all"],
                    cwd=repo_root, capture_output=True, text=True, encoding="utf-8",
                    timeout=10,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                self.logger.error("Impossibile leggere lo stato Git per /git branch: %s", exc)
                return self._response(
                    {"error": localized_message("api.git.statusUnavailable")}, 503,
                )
            if status.returncode != 0:
                detail = (status.stderr or status.stdout).strip()[:1000]
                return self._response({
                    "error": localized_message(
                        "api.git.statusFailed",
                        {"detail": f": {detail}" if detail else ""},
                    ),
                }, 500)
            label = current_branch or "HEAD scollegato"
            return self._response({
                "reply": localized_message(
                    "api.git.currentBranch", {"branch": label},
                ),
                "branch": current_branch,
                "dirty": bool(status.stdout),
                "cwd_name": cwd.name or str(cwd),
            })

        if git_action.startswith("branch_"):
            if (
                not branch_name or len(branch_name) > 255
                or "\x00" in branch_name or branch_name.startswith("-")
            ):
                return self._response(
                    {"error": localized_message("api.git.invalidBranchName")}, 400,
                )
            checked_name = self.run_process(
                ["git", "check-ref-format", f"refs/heads/{branch_name}"],
                cwd=repo_root, capture_output=True, text=True, encoding="utf-8", timeout=5,
            )
            if checked_name.returncode != 0:
                return self._response(
                    {"error": localized_message("api.git.invalidBranchName")}, 400,
                )
            current_branch, error = read_current_branch()
            if error:
                return error

            if git_action == "branch_create":
                created = self.run_process(
                    ["git", "branch", "--", branch_name], cwd=repo_root,
                    capture_output=True, text=True, encoding="utf-8", timeout=10,
                )
                if created.returncode != 0:
                    detail = (created.stderr or created.stdout).strip()[:1000]
                    return self._response({
                        "error": localized_message(
                            "api.git.branchCreateFailed",
                            {"detail": f": {detail}" if detail else ""},
                        ),
                    }, 409)
                return self._response({
                    "reply": localized_message(
                        "api.git.branchCreated", {"branch": branch_name},
                    ),
                    "branch": current_branch,
                    "cwd_name": cwd.name or str(cwd),
                })

            if git_action == "branch_delete" and branch_name == current_branch:
                return self._response(
                    {"error": localized_message("api.git.deleteActiveBranch")}, 409
                )

            exists = self.run_process(
                ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch_name}"],
                cwd=repo_root, capture_output=True, text=True, encoding="utf-8", timeout=5,
            )
            if exists.returncode == 1:
                return self._response(
                    {
                        "error": localized_message(
                            "api.git.localBranchNotFound",
                            {"branch": branch_name},
                        ),
                    }, 404,
                )
            if exists.returncode != 0:
                return self._response(
                    {"error": localized_message("api.git.branchCheckFailed")}, 500
                )

            if git_action in {"branch_switch", "branch_delete"}:
                safety_error = repository_safety_error()
                if safety_error:
                    return safety_error

            if git_action == "branch_switch":
                if branch_name == current_branch:
                    return self._response({
                        "reply": localized_message(
                            "api.git.branchAlreadyActive", {"branch": branch_name},
                        ),
                        "branch": current_branch,
                        "cwd_name": cwd.name or str(cwd),
                    })
                switched = self.run_process(
                    ["git", "switch", "--", branch_name], cwd=repo_root,
                    capture_output=True, text=True, encoding="utf-8", timeout=15,
                )
                if switched.returncode != 0:
                    detail = (switched.stderr or switched.stdout).strip()[:1000]
                    return self._response({
                        "error": localized_message(
                            "api.git.branchSwitchFailed",
                            {"detail": f": {detail}" if detail else ""},
                        ),
                    }, 409)
                return self._response({
                    "reply": localized_message(
                        "api.git.branchSwitched", {"branch": branch_name},
                    ),
                    "branch": branch_name,
                    "cwd_name": cwd.name or str(cwd),
                })

            deleted = self.run_process(
                ["git", "branch", "-d", "--", branch_name], cwd=repo_root,
                capture_output=True, text=True, encoding="utf-8", timeout=15,
            )
            if deleted.returncode != 0:
                detail = (deleted.stderr or deleted.stdout).strip()[:1000]
                return self._response({
                    "error": localized_message(
                        "api.git.branchDeleteFailed",
                        {"detail": f": {detail}" if detail else ""},
                    ),
                }, 409)
            return self._response({
                "reply": localized_message(
                    "api.git.branchDeleted", {"branch": branch_name},
                ),
                "branch": current_branch,
                "cwd_name": cwd.name or str(cwd),
            })

        if git_action == "pull":
            safety_error = repository_safety_error()
            if safety_error:
                return safety_error
            auth_notice = None
            try:
                with self.github_auth_lock:
                    auth_notice = self.switch_repository_github_account(
                        repo_root, self.load_default_user(db), for_pull=True,
                    )
                    pulled = self.run_process(
                        ["git", "pull"], cwd=repo_root, capture_output=True, text=True,
                        encoding="utf-8", timeout=120,
                        env={**self.environment, "GIT_TERMINAL_PROMPT": "0"},
                    )
            except GitHubAuthError as exc:
                return self._response({
                    "error": exc.message if isinstance(exc, LocalizedError) else str(exc),
                }, 409)
            except (OSError, subprocess.SubprocessError) as exc:
                self.logger.error("Esecuzione del comando /git pull non riuscita: %s", exc)
                return self._response({
                    "error": localized_message(
                        "api.git.pullUnavailable",
                        {"notice": localized_message("api.git.auth.noticePrefix", {"notice": auth_notice}) if auth_notice else ""},
                    ),
                }, 503)
            output = (pulled.stdout + pulled.stderr).strip()
            if pulled.returncode != 0:
                detail = output[:1500]
                return self._response({
                    "error": localized_message(
                        "api.git.pullFailed",
                        {
                            "notice": localized_message("api.git.auth.noticePrefix", {"notice": auth_notice}) if auth_notice else "",
                            "detail": f": {detail}" if detail else "",
                        },
                    ),
                }, 502)
            return self._response({
                "reply": output or localized_message("api.git.pullCompleted"),
                "notice": auth_notice,
            })

        if git_action == "status":
            try:
                status = self.run_process(
                    ["git", "-c", "color.status=false", "status", "--short", "--branch",
                     "--untracked-files=all"],
                    cwd=repo_root, capture_output=True, text=True, encoding="utf-8",
                    timeout=10,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                self.logger.error("Impossibile leggere lo stato Git per /git status: %s", exc)
                return self._response(
                    {"error": localized_message("api.git.statusUnavailable")}, 503,
                )
            if status.returncode != 0:
                detail = (status.stderr or status.stdout).strip()[:1000]
                return self._response({
                    "error": localized_message(
                        "api.git.statusFailed",
                        {"detail": f": {detail}" if detail else ""},
                    ),
                }, 500)
            return self._response({
                "reply": status.stdout.strip()
                or localized_message("api.git.statusEmpty"),
            })

        auth_notice = None
        if git_action == "push":
            try:
                with self.github_auth_lock:
                    auth_notice = self.switch_repository_github_account(
                        repo_root, self.load_default_user(db),
                    )
                    pushed = self.run_process(
                        ["git", "push"], cwd=repo_root, capture_output=True, text=True,
                        encoding="utf-8", timeout=120,
                        env={**self.environment, "GIT_TERMINAL_PROMPT": "0"},
                    )
            except GitHubAuthError as exc:
                return self._response({
                    "error": exc.message if isinstance(exc, LocalizedError) else str(exc),
                }, 409)
            except (OSError, subprocess.SubprocessError) as exc:
                self.logger.error("Esecuzione del comando /git push non riuscita: %s", exc)
                return self._response({
                    "error": localized_message(
                        "api.git.pushUnavailable",
                        {"notice": localized_message("api.git.auth.noticePrefix", {"notice": auth_notice}) if auth_notice else ""},
                    ),
                }, 503)
            output = (pushed.stdout + pushed.stderr).strip()
            if pushed.returncode != 0:
                detail = output[:1500]
                return self._response({
                    "error": localized_message(
                        "api.git.pushFailed",
                        {
                            "notice": localized_message("api.git.auth.noticePrefix", {"notice": auth_notice}) if auth_notice else "",
                            "detail": f": {detail}" if detail else "",
                        },
                    ),
                }, 502)
            return self._response({
                "reply": output or localized_message("api.git.pushCompleted"),
                "notice": auth_notice,
            })

        try:
            def commit_snapshot():
                values = []
                for args, allowed in (
                    (["git", "write-tree"], {0}),
                    (["git", "rev-parse", "--verify", "--quiet", "HEAD"], {0, 1}),
                    (["git", "symbolic-ref", "--quiet", "HEAD"], {0, 1}),
                ):
                    result = self.run_process(
                        args, cwd=repo_root, capture_output=True, text=True,
                        encoding="utf-8", timeout=10,
                    )
                    if result.returncode not in allowed:
                        raise subprocess.SubprocessError("Git index or HEAD unavailable")
                    values.append(result.stdout.strip())
                return {"tree": values[0], "head": values[1], "branch": values[2],
                        "repository": str(repo_root), "directory": str(cwd)}

            if commit_confirmation is not None:
                if message is not None or not isinstance(commit_confirmation, dict):
                    return self._response({"error": localized_message("api.git.commitChanged")}, 409)
                previous_message = commit_confirmation.get("message")
                if (
                    not isinstance(previous_message, str) or not previous_message.strip()
                    or len(previous_message) > 72 or re.search(r"[\x00-\x1f\x7f]", previous_message)
                    or commit_confirmation != {**commit_snapshot(), "message": previous_message}
                ):
                    return self._response({"error": localized_message("api.git.commitChanged")}, 409)
                if commit_revision is None:
                    message = previous_message

            staged = self.run_process(
                ["git", "diff", "--cached", "--quiet"], cwd=repo_root,
                capture_output=True, text=True, encoding="utf-8", timeout=5,
            )
            if staged.returncode not in {0, 1}:
                return self._response(
                    {"error": localized_message("api.git.stagedCheckFailed")}, 500
                )
            had_staged_changes = staged.returncode == 1
            if had_staged_changes and commit_scope is None and commit_confirmation is None:
                return self._response({
                    "commit_scope_required": True,
                    "reply": localized_message("api.git.chooseCommitScope"),
                })
            if commit_scope == "staged" and not had_staged_changes:
                return self._response(
                    {"error": localized_message("api.git.noStagedChanges")}, 409
                )
            if commit_confirmation is None and (not had_staged_changes or commit_scope == "all"):
                add_result = self.run_process(
                    ["git", "add", "."], cwd=cwd, capture_output=True, text=True,
                    encoding="utf-8", timeout=30,
                )
                if add_result.returncode != 0:
                    detail = (add_result.stderr or add_result.stdout).strip()[:1000]
                    return self._response({
                        "error": localized_message(
                            "api.git.addFailed",
                            {"detail": f": {detail}" if detail else ""},
                        ),
                    }, 500)
                staged = self.run_process(
                    ["git", "diff", "--cached", "--quiet"], cwd=repo_root,
                    capture_output=True, text=True, encoding="utf-8", timeout=5,
                )
            if staged.returncode == 0:
                return self._response(
                    {"error": localized_message("api.git.noChangesToCommit")}, 409
                )
            if staged.returncode != 1:
                return self._response(
                    {"error": localized_message("api.git.stagedCheckFailed")}, 500
                )
            if message is None:
                try:
                    snapshot = commit_snapshot()
                    diff = self.run_process(
                        ["git", "diff", "--cached", "--no-ext-diff", "--unified=3"],
                        cwd=repo_root, capture_output=True, text=True, encoding="utf-8",
                        timeout=15,
                    )
                    if diff.returncode != 0:
                        detail = (diff.stderr or diff.stdout).strip()[:1000]
                        raise RuntimeError(detail or "impossibile leggere le modifiche")
                    diff_bytes = diff.stdout.encode("utf-8")
                    diff_section = self.build_commit_diff_context(diff.stdout, None, db)
                    if len(diff_bytes) > 100_000:
                        summary = self.run_process(
                            ["git", "diff", "--cached", "--stat", "--compact-summary"],
                            cwd=repo_root, capture_output=True, text=True,
                            encoding="utf-8", timeout=15,
                        )
                        if summary.returncode != 0:
                            detail = (summary.stderr or summary.stdout).strip()[:1000]
                            raise RuntimeError(
                                detail or "impossibile riassumere le modifiche"
                            )
                        summary_text = summary.stdout.encode("utf-8")[:10_000].decode(
                            "utf-8", errors="ignore"
                        )
                        excerpt = diff_bytes[:75_000].decode("utf-8", errors="ignore")
                        diff_section = self.build_commit_diff_context(
                            excerpt, summary_text, db,
                        )
                    prompt = self.build_commit_prompt(diff_section, db)
                    if commit_revision is not None:
                        prompt += "\n\n" + self.build_commit_revision_prompt(
                            json.dumps(previous_message, ensure_ascii=False),
                            json.dumps(commit_revision.strip(), ensure_ascii=False), db,
                        )
                    message = self.generate_commit_message(prompt, db)
                    if (
                        not isinstance(message, str) or not message.strip()
                        or len(message) > 72 or re.search(r"[\x00-\x1f\x7f]", message)
                    ):
                        raise ValueError("messaggio generato non valido")
                    if snapshot != commit_snapshot():
                        return self._response({"error": localized_message("api.git.commitChanged")}, 409)
                    return self._response({
                        "commit_confirmation": {**snapshot, "message": message},
                    })
                except (
                    OSError, subprocess.SubprocessError, RuntimeError, ValueError,
                    TimeoutError, ImportError,
                ) as exc:
                    if not had_staged_changes:
                        try:
                            reset = self.run_process(
                                ["git", "reset"], cwd=repo_root, capture_output=True,
                                text=True, encoding="utf-8", timeout=10,
                            )
                            if reset.returncode != 0:
                                reset_detail = (reset.stderr or reset.stdout).strip()[:500]
                                self.logger.error(
                                    "Impossibile rimuovere dallo staging le modifiche dopo "
                                    "un errore di generazione: %s", reset_detail,
                                )
                                return self._response({
                                    "error": localized_message(
                                        "api.git.commitMessageFailedStaged",
                                    ),
                                }, 500)
                        except (OSError, subprocess.SubprocessError):
                            self.logger.exception(
                                "Impossibile rimuovere dallo staging le modifiche dopo "
                                "un errore di generazione"
                            )
                            return self._response({
                                "error": localized_message(
                                    "api.git.commitMessageFailedStagedMaybe",
                                ),
                            }, 500)
                    self.logger.error(
                        "Generazione del messaggio di commit non riuscita: %s", exc
                    )
                    return self._response({
                        "error": localized_message(
                            "api.git.commitMessageGenerationFailed",
                            {
                                "detail": (
                                    exc.message if isinstance(exc, LocalizedError)
                                    else str(exc)
                                ),
                                "stagedHint": (
                                    localized_message("api.git.stagedChangesKept")
                                    if had_staged_changes else ""
                                ),
                            },
                        ),
                    }, 503)
            with self.github_auth_lock:
                auth_notice = self.switch_repository_github_account(
                    repo_root, self.load_default_user(db),
                )
                if commit_confirmation is not None and commit_confirmation != {
                    **commit_snapshot(), "message": message,
                }:
                    return self._response({
                        "error": localized_message("api.git.commitChanged"),
                        "notice": auth_notice,
                    }, 409)
                committed = self.run_process(
                    ["git", "commit", "-m", message], cwd=repo_root,
                    capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
        except GitHubAuthError as exc:
            return self._response({
                "error": localized_message(
                    "api.git.commitAuthFailed", {
                        "detail": exc.message if isinstance(exc, LocalizedError) else str(exc),
                    },
                ),
            }, 409)
        except (OSError, subprocess.SubprocessError) as exc:
            self.logger.error("Esecuzione del comando /git non riuscita: %s", exc)
            return self._response({
                "error": localized_message(
                    "api.git.executionFailed",
                    {"notice": localized_message("api.git.auth.noticePrefix", {"notice": auth_notice}) if auth_notice else ""},
                ),
            }, 503)
        if committed.returncode != 0:
            detail = (committed.stderr or committed.stdout).strip()[:1000]
            return self._response({
                "error": localized_message(
                    "api.git.commitFailed",
                    {
                        "notice": localized_message("api.git.auth.noticePrefix", {"notice": auth_notice}) if auth_notice else "",
                        "detail": f": {detail}" if detail else "",
                    },
                ),
            }, 500)
        return self._response({
            "reply": committed.stdout.strip()
            or localized_message("api.git.commitCreated"),
            "notice": auth_notice,
        })
