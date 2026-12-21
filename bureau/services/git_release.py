"""Prepare and publish explicitly confirmed GitHub releases."""

import json
import re
import subprocess

from bureau.core.service_result import LocalizedError, LocalizedRuntimeError, localized_message
from service_updates import _redact_detail, github_repository_from_url


_TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def normalize_release_version(version):
    if not isinstance(version, str) or len(version) > 100:
        return None
    tag = version if version.startswith("v") else f"v{version}"
    return tag if _TAG.fullmatch(tag) else None


def release_command(service, repo_root, db, version, confirmed, revision=None):
    if revision is not None and (
        not isinstance(revision, str) or not revision.strip()
        or len(revision) > 4000 or "\x00" in revision or confirmed is None
    ):
        return {"error": localized_message("api.git.releaseRevisionInvalid")}, 400
    env = {
        **service.environment, "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "never", "GH_PROMPT_DISABLED": "1",
    }

    def run(*args):
        try:
            result = service.run_process(
                list(args), cwd=repo_root, capture_output=True, text=True,
                encoding="utf-8", timeout=120, env=env,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise LocalizedRuntimeError(
                "api.git.releaseCommandFailed",
                {"command": args[0], "detail": _redact_detail(exc)},
            ) from exc
        if result.returncode:
            raise LocalizedRuntimeError(
                "api.git.releaseCommandFailed",
                {"command": args[0], "detail": _redact_detail(
                    (result.stderr or result.stdout).strip()[:1500],
                )},
            )
        return result.stdout.strip()

    try:
        with service.github_auth_lock:
            branch = run("git", "branch", "--show-current")
            head = run("git", "rev-parse", "HEAD")
            if not branch or not _SHA.fullmatch(head):
                raise LocalizedRuntimeError("api.git.releaseBranchRequired")
            if run("git", "status", "--porcelain", "--untracked-files=normal"):
                raise LocalizedRuntimeError("api.git.unsavedChangesPresent")
            urls = run("git", "config", "--get-all", "remote.origin.url").splitlines()
            push_urls = run("git", "remote", "get-url", "--push", "--all", "origin").splitlines()
            if len(urls) != 1 or len(push_urls) != 1:
                raise LocalizedRuntimeError("api.git.releaseOriginRequired")
            repository = github_repository_from_url(urls[0])
            if github_repository_from_url(push_urls[0]).casefold() != repository.casefold():
                raise LocalizedRuntimeError("api.git.releaseOriginRequired")
            auth_notice = service.switch_repository_github_account(
                repo_root, service.load_default_user(db),
            )
            identity = run("gh", "api", f"repos/{repository}", "--jq", ".full_name")
            if identity.casefold() != repository.casefold():
                raise LocalizedRuntimeError("api.git.releaseOriginRequired")
            remote_head = run("git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}")
            if remote_head != f"{head}\trefs/heads/{branch}":
                raise LocalizedRuntimeError("api.git.releasePushRequired")
            remote_tags = run("git", "ls-remote", "--tags", "--refs", "origin")
            local_tags = run("git", "tag", "--list")
            versions = []
            for tag in [*local_tags.splitlines(), *(
                line.split("\t", 1)[1].removeprefix("refs/tags/")
                for line in remote_tags.splitlines()
                if "\trefs/tags/" in line
            )]:
                match = _TAG.fullmatch(tag)
                if match:
                    versions.append((tuple(map(int, match.groups())), tag))
            if versions:
                previous_version, previous_tag = max(versions)
                major, minor, patch = previous_version
                tag = f"v{major}.{minor}.{patch + 1}"
            else:
                previous_tag = None
                tag = "v0.1.0"
            if version is not None:
                tag = normalize_release_version(version)
                if tag is None:
                    return {"error": localized_message("api.git.invalidReleaseVersion")}, 400
                if any(existing_tag == tag for _, existing_tag in versions):
                    raise LocalizedRuntimeError(
                        "api.git.releaseChanged" if confirmed is not None
                        else "api.git.releaseTagExists"
                    )
            if confirmed is None or revision is not None:
                if revision is not None:
                    if not isinstance(confirmed, dict):
                        raise LocalizedRuntimeError("api.git.releaseChanged")
                    old_message = confirmed.get("message")
                    if (
                        not isinstance(old_message, str) or not old_message.strip()
                        or len(old_message) > 12_000 or "\x00" in old_message
                        or confirmed != {
                            "repository": repository, "branch": branch, "head": head,
                            "tag": tag, "message": old_message, "generated": True,
                            "previous_tag": previous_tag,
                        }
                    ):
                        raise LocalizedRuntimeError("api.git.releaseChanged")
                log_args = [
                    "git", "log", "--no-merges", "--format=%h %s%n%b",
                    "--max-count=100",
                ]
                log_args.append(
                    f"{previous_tag}..{head}" if previous_tag else head
                )
                commits = run(*log_args)
                prompt = service.build_release_prompt(
                    tag, previous_tag or "", commits[:20_000], db,
                )
                if revision is not None:
                    prompt += "\n\n" + service.build_release_revision_prompt(
                        json.dumps(old_message, ensure_ascii=False),
                        json.dumps(revision.strip(), ensure_ascii=False), db,
                    )
                message = service.generate_release_notes(prompt, db)
                if not isinstance(message, str):
                    raise LocalizedRuntimeError("api.git.releaseNotesInvalid")
                message = message.strip()
            else:
                if not isinstance(confirmed, dict):
                    raise LocalizedRuntimeError("api.git.releaseChanged")
                message = confirmed.get("message")
            if (
                not isinstance(message, str) or not message
                or len(message) > 12_000 or "\x00" in message
            ):
                if confirmed is not None and revision is None:
                    raise LocalizedRuntimeError("api.git.releaseChanged")
                raise LocalizedRuntimeError("api.git.releaseNotesInvalid")
            proposal = {
                "repository": repository, "branch": branch, "head": head,
                "tag": tag, "message": message, "generated": True,
                "previous_tag": previous_tag,
            }
            if confirmed is None or revision is not None:
                return {"release_confirmation": proposal}, 200
            if not isinstance(confirmed, dict) or confirmed != proposal:
                raise LocalizedRuntimeError("api.git.releaseChanged")

            if (run("git", "rev-parse", "HEAD") != head
                    or run("git", "branch", "--show-current") != branch
                    or run("git", "status", "--porcelain", "--untracked-files=normal")):
                raise LocalizedRuntimeError("api.git.releaseChanged")
            try:
                run("git", "tag", "-a", tag, head, "-m", message)
                pushed = run("git", "push", "--porcelain", "origin",
                             f"refs/tags/{tag}:refs/tags/{tag}")
                if not any(line.startswith("*\t") for line in pushed.splitlines()):
                    raise LocalizedRuntimeError("api.git.releaseTagExists")
                remote_tag = run("git", "ls-remote", "--tags", "origin",
                                 f"refs/tags/{tag}^{{}}")
                if remote_tag != f"{head}\trefs/tags/{tag}^{{}}":
                    raise LocalizedRuntimeError("api.git.releaseChanged")
                run("gh", "release", "create", tag, "--repo", repository,
                    "--verify-tag", "--title", tag, "--notes", message)
            except LocalizedRuntimeError as exc:
                raise LocalizedRuntimeError(
                    "api.git.releasePartial",
                    {"tag": tag, "detail": exc.message},
                ) from exc
            return {"reply": localized_message(
                "api.git.releaseCreated",
                {"repository": repository, "tag": tag, "head": head},
            ), "notice": auth_notice}, 200
    except (OSError, RuntimeError, ValueError, ImportError) as exc:
        if isinstance(exc, LocalizedError):
            return {"error": exc.message}, 409
        service.logger.exception("Git release failed")
        return {"error": str(exc)}, 502
