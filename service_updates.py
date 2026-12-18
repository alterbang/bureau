"""GitHub Release selection and repository updates for Bureau."""

import json
import os
from pathlib import Path
import re
import subprocess
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from bureau.core.service_result import LocalizedError, LocalizedRuntimeError, localized_message


_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_STABLE_TAG = re.compile(r"^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_FULL_SHA = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")


class UpdatePreconditionError(RuntimeError):
    """The selected update was rejected before changing code or dependencies."""


class LocalizedUpdatePreconditionError(LocalizedError, UpdatePreconditionError):
    pass


def _redact_detail(value):
    value = re.sub(r"(https?://)[^/\s@]+@", r"\1[redacted]@", str(value))
    return re.sub(r"(?i)(token|password|authorization)=([^&\s]+)", r"\1=[redacted]", value)


def run_update_command(directory, arguments, timeout):
    environment = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "never",
        "GH_PROMPT_DISABLED": "1",
        "GH_NO_UPDATE_NOTIFIER": "1",
    }
    try:
        result = subprocess.run(
            arguments, cwd=directory, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout, env=environment,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise LocalizedRuntimeError(
            "service.update.commandUnavailable",
            {"command": arguments[0], "detail": _redact_detail(exc)},
        ) from exc
    if result.returncode:
        detail = (result.stderr.strip() or result.stdout.strip())[-4000:]
        raise LocalizedRuntimeError(
            "service.update.commandFailed",
            {"command": arguments[0], "detail": _redact_detail(detail)},
        )
    return result.stdout.strip()


def update_git(directory, *arguments):
    return run_update_command(directory, ["git", *arguments], 60)


def github_repository_from_url(remote_url):
    """Return owner/repo only for HTTPS or SSH URLs hosted on github.com."""
    parsed = urlparse(remote_url)
    if parsed.scheme == "https" and parsed.hostname == "github.com":
        path = parsed.path.lstrip("/")
    elif parsed.scheme == "ssh" and parsed.hostname == "github.com":
        path = parsed.path.lstrip("/")
    elif not parsed.scheme and remote_url.startswith("git@github.com:"):
        path = remote_url.removeprefix("git@github.com:")
    else:
        raise LocalizedRuntimeError("service.update.githubOriginRequired")
    if parsed.query or parsed.fragment or (
        parsed.scheme == "https" and (parsed.username or parsed.password)
    ) or (
        parsed.scheme == "ssh" and parsed.username not in {None, "git"}
    ):
        raise LocalizedRuntimeError("service.update.githubOriginRequired")
    path = path.removesuffix(".git").rstrip("/")
    if not _REPOSITORY.fullmatch(path):
        raise LocalizedRuntimeError("service.update.githubOriginRequired")
    return path


def _github_endpoint(repository, suffix):
    if not _REPOSITORY.fullmatch(repository):
        raise LocalizedRuntimeError("service.update.githubOriginRequired")
    owner, name = repository.split("/", 1)
    return f"https://api.github.com/repos/{quote(owner)}/{quote(name)}{suffix}"


def _gh_api(directory, url, *, paginate=False):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "api.github.com":
        raise LocalizedRuntimeError("service.update.githubApiInvalid")
    endpoint = parsed.path.lstrip("/")
    if parsed.query:
        endpoint += f"?{parsed.query}"
    arguments = ["gh", "api"]
    if paginate:
        arguments.append("--paginate")
    arguments.append(endpoint)
    try:
        output = run_update_command(directory, arguments, 30)
        if paginate:
            pages = []
            decoder = json.JSONDecoder()
            remaining = output.strip()
            while remaining:
                page, end = decoder.raw_decode(remaining)
                pages.append(page)
                remaining = remaining[end:].lstrip()
            if not pages or any(not isinstance(page, list) for page in pages):
                raise LocalizedRuntimeError("service.update.githubApiInvalid")
            return [item for page in pages for item in page]
        return json.loads(output)
    except (RuntimeError, json.JSONDecodeError) as exc:
        detail = exc.message if isinstance(exc, LocalizedError) else _redact_detail(exc)
        raise LocalizedRuntimeError(
            "service.update.githubAccessFailed",
            {"detail": detail},
        ) from exc


def _github_json(directory, url, *, paginate=False):
    request = Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "Bureau-release-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8")), response.headers.get("Link", "")
    except HTTPError as exc:
        if exc.code in {401, 403, 404}:
            return _gh_api(directory, url, paginate=paginate), ""
        raise LocalizedRuntimeError(
            "service.update.githubApiFailed",
            {"detail": f"HTTP {exc.code}"},
        ) from exc
    except (OSError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise LocalizedRuntimeError(
            "service.update.githubApiFailed",
            {"detail": _redact_detail(exc)},
        ) from exc


def read_github_releases(directory, repository):
    """Read all releases and verify the remote repository identity."""
    repository_url = _github_endpoint(repository, "")
    repository_data, _ = _github_json(directory, repository_url)
    if (not isinstance(repository_data, dict)
            or str(repository_data.get("full_name", "")).casefold() != repository.casefold()):
        raise LocalizedRuntimeError("service.update.githubIdentityMismatch")

    releases_url = _github_endpoint(repository, "/releases?per_page=100&page=1")
    releases_path = urlparse(releases_url).path
    releases = []
    while releases_url:
        page, link_header = _github_json(directory, releases_url, paginate=True)
        if not isinstance(page, list) or any(not isinstance(item, dict) for item in page):
            raise LocalizedRuntimeError("service.update.githubApiInvalid")
        releases.extend(page)
        next_url = re.search(r'<([^>]+)>;\s*rel="next"', link_header)
        releases_url = next_url.group(1) if next_url else ""
        if releases_url and (
            urlparse(releases_url).scheme != "https"
            or urlparse(releases_url).hostname != "api.github.com"
            or urlparse(releases_url).path != releases_path
            or urlparse(releases_url).username
            or urlparse(releases_url).password
        ):
            raise LocalizedRuntimeError("service.update.githubApiInvalid")
    return releases


def _stable_releases(releases):
    candidates = []
    seen = set()
    seen_ids = set()
    for release in releases:
        tag = release.get("tag_name")
        match = _STABLE_TAG.fullmatch(tag) if isinstance(tag, str) else None
        if not match:
            continue
        if (not isinstance(release.get("draft"), bool)
                or not isinstance(release.get("prerelease"), bool)):
            raise LocalizedRuntimeError("service.update.githubApiInvalid")
        if release["draft"] or release["prerelease"]:
            continue
        release_id = release.get("id")
        if isinstance(release_id, bool) or not isinstance(release_id, int):
            raise LocalizedRuntimeError("service.update.githubApiInvalid")
        if tag in seen or release_id in seen_ids:
            raise LocalizedRuntimeError("service.update.githubApiInvalid")
        seen.add(tag)
        seen_ids.add(release_id)
        notes = release.get("body")
        if notes is not None and not isinstance(notes, str):
            raise LocalizedRuntimeError("service.update.githubApiInvalid")
        candidates.append({
            "release_id": release_id,
            "tag": tag,
            "version": tag[1:],
            "version_key": tuple(int(part) for part in match.groups()),
            "notes": notes or "",
        })
    return sorted(candidates, key=lambda release: release["version_key"], reverse=True)


def _tag_targets(directory):
    output = update_git(directory, "ls-remote", "--tags", "origin")
    refs = {}
    peeled = {}
    for line in output.splitlines():
        try:
            sha, ref = line.split("\t", 1)
        except ValueError:
            raise LocalizedRuntimeError("service.update.tagUnverifiable") from None
        if not _FULL_SHA.fullmatch(sha):
            raise LocalizedRuntimeError("service.update.tagUnverifiable")
        if ref.endswith("^{}"):
            peeled[ref[:-3]] = sha
        elif ref.startswith("refs/tags/"):
            refs[ref] = sha
    return {
        ref.removeprefix("refs/tags/"): peeled.get(ref, sha)
        for ref, sha in refs.items()
    }


def _fetch_release_commit(directory, release, expected_target=None):
    tag = release["tag"]
    remote_target = _tag_targets(directory).get(tag)
    if not remote_target or not _FULL_SHA.fullmatch(remote_target):
        raise LocalizedRuntimeError("service.update.tagUnverifiable")
    if expected_target and remote_target != expected_target:
        raise LocalizedUpdatePreconditionError("service.update.tagChanged")
    update_git(directory, "fetch", "--no-tags", "origin", f"refs/tags/{tag}")
    fetched = update_git(directory, "rev-parse", "FETCH_HEAD^{commit}")
    if not _FULL_SHA.fullmatch(fetched) or fetched != remote_target:
        raise LocalizedRuntimeError("service.update.tagChanged")
    if expected_target and fetched != expected_target:
        raise LocalizedUpdatePreconditionError("service.update.tagChanged")
    return fetched


def _is_ancestor(directory, ancestor, descendant):
    try:
        result = subprocess.run(
            ["git", "merge-base", "--is-ancestor", ancestor, descendant],
            cwd=directory, capture_output=True, text=True, timeout=30,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise LocalizedRuntimeError(
            "service.update.commandUnavailable",
            {"command": "git", "detail": _redact_detail(exc)},
        ) from exc
    if result.returncode not in (0, 1):
        raise LocalizedRuntimeError(
            "service.update.commandFailed",
            {"command": "git", "detail": _redact_detail(result.stderr.strip())},
        )
    return result.returncode == 0


def _repository_state(directory):
    root = update_git(directory, "rev-parse", "--show-toplevel")
    if Path(root).resolve() != Path(directory).resolve():
        raise LocalizedRuntimeError("service.update.rootRequired")
    remote_urls = update_git(
        directory, "config", "--get-all", "remote.origin.url",
    ).splitlines()
    if len(remote_urls) != 1:
        raise LocalizedRuntimeError("service.update.githubOriginRequired")
    remote_url = remote_urls[0]
    repository = github_repository_from_url(remote_url)
    branch = update_git(directory, "branch", "--show-current") or None
    head = update_git(directory, "rev-parse", "HEAD")
    dirty = bool(update_git(
        directory, "status", "--porcelain", "--untracked-files=normal",
    ))
    return {
        "repository": repository,
        "branch": branch,
        "head": head,
        "dirty": dirty,
    }


def inspect_update_repository(directory):
    state = _repository_state(directory)
    releases = _stable_releases(read_github_releases(directory, state["repository"]))
    base = {
        "repository": state["repository"],
        "branch": state["branch"],
        "head": state["head"],
        "installed_version": None,
        "release_id": None,
        "tag": None,
        "version": None,
        "target": None,
        "notes": "",
        "available": False,
        "blocked": None,
        "state": "no_release" if not releases else "up_to_date",
    }
    if not releases:
        if state["dirty"]:
            base["blocked"] = localized_message("service.update.localChanges")
        return base

    targets = _tag_targets(directory)
    for release in releases:
        if targets.get(release["tag"]) == state["head"]:
            base["installed_version"] = release["version"]
            break
    latest = releases[0]
    target = _fetch_release_commit(directory, latest)
    base.update({
        "release_id": latest["release_id"],
        "tag": latest["tag"],
        "version": latest["version"],
        "target": target,
        "notes": latest["notes"],
    })
    if state["head"] == target or _is_ancestor(directory, target, state["head"]):
        base["state"] = "up_to_date"
    elif _is_ancestor(directory, state["head"], target):
        base["available"] = True
        base["state"] = "available"
    else:
        base["available"] = True
        base["state"] = "diverged"
        base["blocked"] = localized_message("service.update.diverged")
    if state["dirty"]:
        base["blocked"] = localized_message("service.update.localChanges")
    return base


def _verify_confirmed_release(directory, expected):
    try:
        state = _repository_state(directory)
        if any(state[key] != expected.get(key) for key in ("repository", "branch", "head")):
            raise LocalizedUpdatePreconditionError("service.update.changed")
        if state["dirty"]:
            raise LocalizedUpdatePreconditionError("service.update.localChanges")
        releases = _stable_releases(read_github_releases(directory, state["repository"]))
        selected = next(
            (release for release in releases if release["release_id"] == expected.get("release_id")),
            None,
        )
        if (not selected or any(selected[key] != expected.get(key)
                                for key in ("tag", "version"))):
            raise LocalizedUpdatePreconditionError("service.update.releaseChanged")
        target = _fetch_release_commit(directory, selected, expected.get("target"))
        if target != expected.get("target"):
            raise LocalizedUpdatePreconditionError("service.update.tagChanged")

        state = _repository_state(directory)
        if any(state[key] != expected.get(key) for key in ("repository", "branch", "head")):
            raise LocalizedUpdatePreconditionError("service.update.changed")
        if state["dirty"]:
            raise LocalizedUpdatePreconditionError("service.update.localChanges")
        if target == state["head"] or _is_ancestor(directory, target, state["head"]):
            raise LocalizedUpdatePreconditionError("service.update.notAvailable")
        if not _is_ancestor(directory, state["head"], target):
            raise LocalizedUpdatePreconditionError("service.update.diverged")
        if _tag_targets(directory).get(selected["tag"]) != target:
            raise LocalizedUpdatePreconditionError("service.update.tagChanged")
        return state, target
    except UpdatePreconditionError:
        raise
    except RuntimeError as exc:
        if isinstance(exc, LocalizedError):
            raise LocalizedUpdatePreconditionError(
                exc.message["$bureau_message"], exc.message["parameters"],
            ) from exc
        raise UpdatePreconditionError(str(exc)) from exc


def apply_repository_update(directory, expected):
    """Install only the verified release selected by the user."""
    state, target = _verify_confirmed_release(directory, expected)

    if state["branch"] is None:
        update_git(directory, "checkout", "--detach", target)
    else:
        update_git(directory, "merge", "--ff-only", "--no-edit", target)
    if update_git(directory, "rev-parse", "HEAD") != target:
        raise LocalizedRuntimeError("service.update.commitMismatch")
    if (update_git(directory, "branch", "--show-current") or None) != state["branch"]:
        raise LocalizedRuntimeError("service.update.branchChanged")
    if update_git(directory, "status", "--porcelain", "--untracked-files=normal"):
        raise LocalizedRuntimeError("service.update.changedDuringUpdate")
