"""Git worktrees created for single chats, outside the repository."""

import os
import re
import subprocess
import time
import uuid
from pathlib import Path

from bureau.core.service_result import LocalizedError

UNUSED_SECONDS = 24 * 3600


class WorktreeError(LocalizedError, RuntimeError):
    status_code = 409


def _inside(path, directory):
    path, directory = (os.path.normcase(os.path.abspath(item)) for item in (path, directory))
    return path == directory or path.startswith(directory + os.sep)


class WorktreeService:
    def __init__(self, *, root, run_process, logger, clock=time.time):
        self.root = Path(root)
        self.run_process = run_process
        self.logger = logger
        self.clock = clock

    def _git(self, directory, *arguments, timeout=10):
        try:
            result = self.run_process(
                ["git", *arguments], cwd=directory, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise WorktreeError("worktree.gitFailed", {"error": str(exc)}) from exc
        if result.returncode:
            raise WorktreeError("worktree.gitFailed", {"error": result.stderr.strip()})
        return result.stdout.strip()

    def available(self, directory):
        """A worktree needs a repository with at least one commit."""
        try:
            self._git(directory, "rev-parse", "--verify", "HEAD^{commit}")
        except WorktreeError:
            return False
        return True

    def create(self, db, directory):
        """Create a worktree at the directory's HEAD; returns the equivalent directory in it."""
        self.prune(db)
        top = Path(self._git(directory, "rev-parse", "--show-toplevel")).resolve()
        # The first entry is the main worktree, also when starting from another one.
        listing = self._git(directory, "worktree", "list", "--porcelain")
        repository = Path(listing.splitlines()[0].removeprefix("worktree ")).resolve()
        name = f"chat-{uuid.uuid4().hex[:8]}"
        branch = f"bureau/{name}"
        folder = re.sub(r"[^\w.-]+", "-", repository.name) or "repository"
        path = self.root / folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        self._git(top, "worktree", "add", "-b", branch, str(path), "HEAD", timeout=300)
        path = path.resolve()
        relative = Path(directory).resolve().relative_to(top)
        db.execute(
            "INSERT INTO worktrees (path, repository, source, branch, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (str(path), str(repository), str(repository / relative), branch, self.clock()),
        )
        db.commit()
        # An untracked source folder does not exist in the new checkout.
        return str(path / relative if (path / relative).is_dir() else path)

    def _row_for(self, db, directory):
        if not directory:
            return None
        return next((row for row in db.execute("SELECT * FROM worktrees").fetchall()
                     if _inside(directory, row["path"])), None)

    def release(self, db, directory):
        """Remove the worktree no chat uses any more; returns its path when kept."""
        row = self._row_for(db, directory)
        if row is None or any(
            _inside(chat["working_directory"], row["path"]) for chat in db.execute(
                "SELECT working_directory FROM chats WHERE working_directory IS NOT NULL",
            )
        ):
            return None
        return None if self._remove(db, row) else row["path"]

    def prune(self, db):
        """Remove worktrees of chats that never received a message."""
        used = [chat["working_directory"] for chat in db.execute(
            "SELECT DISTINCT c.working_directory FROM chats c JOIN chat_jobs j ON j.chat_id = c.id "
            "WHERE c.working_directory IS NOT NULL",
        )]
        for row in db.execute(
            "SELECT * FROM worktrees WHERE created_at < ?", (self.clock() - UNUSED_SECONDS,),
        ).fetchall():
            if not any(_inside(directory, row["path"]) for directory in used):
                self._remove(db, row)

    def _remove(self, db, row):
        """Never discard work: changes keep the worktree, own commits keep the branch."""
        try:
            if Path(row["path"]).is_dir():
                if self._git(row["path"], "status", "--porcelain", "--untracked-files=all"):
                    return False
                self._git(row["repository"], "worktree", "remove", row["path"], timeout=60)
        except WorktreeError as exc:
            self.logger.warning("Worktree %s non rimosso: %s", row["path"], exc.message)
            return False
        db.execute("DELETE FROM worktrees WHERE path = ?", (row["path"],))
        db.commit()
        try:
            self._git(row["repository"], "worktree", "prune")
            self._git(row["repository"], "branch", "-d", row["branch"])
        except WorktreeError as exc:
            self.logger.info("Branch %s conservato: %s", row["branch"], exc.message)
        return True

    @staticmethod
    def annotate(db, chats):
        rows = db.execute("SELECT * FROM worktrees").fetchall()
        for chat in chats if rows else ():
            directory = chat.get("cwd")
            row = next((row for row in rows if isinstance(directory, str) and directory
                        and _inside(directory, row["path"])), None)
            if row:
                chat["worktree"] = {"source": row["source"], "branch": row["branch"]}
