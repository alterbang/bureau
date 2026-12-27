"""Search of project files for composer mentions."""

import os
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

MAX_FILES = 20000
MAX_RESULTS = 20
WALK_SECONDS = 2
CACHE_SECONDS = 10
SKIPPED_DIRECTORIES = {"node_modules", "__pycache__", "venv"}


class ProjectFilesService:
    def __init__(self, *, run_process, logger):
        self.run_process = run_process
        self.logger = logger
        self.lock = threading.Lock()
        self.cached = (None, 0, [])

    def search(self, directory, query):
        """Relative paths, best match first, of existing files under the directory."""
        root = Path(directory).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise NotADirectoryError(str(root))
        query = query.replace("\\", "/").lower()
        ranked = []
        for path in self._files(root):
            lowered = path.lower()
            name = lowered.rpartition("/")[2]
            rank = (0 if name.startswith(query) else 1 if query in name
                    else 2 if query in lowered else None)
            if rank is not None:
                ranked.append((rank, path.count("/"), len(path), lowered, path))
        results = []
        for *_, path in sorted(ranked):
            # Git still lists tracked files deleted from the working tree.
            if (root / path).is_file():
                results.append(path)
                if len(results) == MAX_RESULTS:
                    break
        return results

    def _files(self, root):
        with self.lock:
            cached_root, expires_at, files = self.cached
            if cached_root != root or time.monotonic() >= expires_at:
                files = self._git_files(root)
                if files is None:
                    files = self._walk(root)
                self.cached = (root, time.monotonic() + CACHE_SECONDS, files)
            return files

    def _git_files(self, root):
        """Files Git tracks or would add; None outside a repository."""
        try:
            result = self.run_process(
                ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                cwd=root, capture_output=True, timeout=5, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.logger.warning("Elenco file Git non disponibile: %s", exc)
            return None
        if result.returncode:
            return None
        paths = result.stdout.decode("utf-8", errors="replace").split("\0")
        return list(dict.fromkeys(path for path in paths if path))[:MAX_FILES]

    @staticmethod
    def _walk(root):
        """Breadth first, so a large folder still offers its nearest files."""
        files, pending = [], deque([root])
        deadline = time.monotonic() + WALK_SECONDS
        while pending and len(files) < MAX_FILES and time.monotonic() < deadline:
            try:
                entries = list(os.scandir(pending.popleft()))
            except OSError:
                continue
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if not entry.name.startswith(".") and entry.name not in SKIPPED_DIRECTORIES:
                            pending.append(Path(entry.path))
                    elif entry.is_file():
                        files.append(Path(entry.path).relative_to(root).as_posix())
                except OSError:
                    continue
        return files[:MAX_FILES]
