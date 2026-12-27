"""Private copies of the files an agent sends to the user."""

import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from bureau.core.providers import valid_session_id


MAX_BYTES = 100 * 1024 * 1024
FILE_ID = re.compile(r"[0-9a-f]{32}")
FILE_URL = re.compile(r"/api/chats/([0-9a-f-]{36})/files/([0-9a-f]{32})")


class SharedFiles:
    """Copies keep a link valid, and unchanged, after the original changes."""

    def __init__(self, root, logger):
        self.root = Path(root)
        self.logger = logger

    def _chat_directory(self, chat_id):
        if not valid_session_id(chat_id):
            return None
        directory = self.root / chat_id
        return directory if directory.resolve() == self.root.resolve() / chat_id else None

    def _describe(self, chat_id, path):
        stat = path.stat()
        return {
            "id": path.parent.name, "name": path.name, "size": stat.st_size,
            "url": f"/api/chats/{chat_id}/files/{path.parent.name}",
            "ts": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(
                timespec="milliseconds").replace("+00:00", "Z"),
        }

    def share(self, chat_id, source, directories):
        """Copy a regular file found inside one of the directories; ValueError explains refusals."""
        directory = self._chat_directory(chat_id)
        if directory is None:
            raise ValueError("invalid chat")
        if not isinstance(source, str) or not source.strip() or "\x00" in source:
            raise ValueError("path must be a non-empty string")
        roots = [Path(item).resolve() for item in directories]
        try:
            path = (roots[0] / Path(source.strip()).expanduser()).resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError("file not found") from exc
        if not any(path.is_relative_to(root) for root in roots):
            raise ValueError("the file is outside the chat's working directories")
        if not path.is_file():
            raise ValueError("not a regular file")
        if path.stat().st_size > MAX_BYTES:
            raise ValueError(f"file larger than {MAX_BYTES // (1024 * 1024)} MB")
        target = directory / uuid.uuid4().hex / path.name
        target.parent.mkdir(parents=True, mode=0o700)
        try:
            shutil.copyfile(path, target)
        except OSError:
            shutil.rmtree(target.parent, ignore_errors=True)
            raise
        return self._describe(chat_id, target)

    def find(self, chat_id, file_id):
        directory = self._chat_directory(chat_id)
        if directory is None or not FILE_ID.fullmatch(file_id):
            return None
        return self._stored_file(directory / file_id)

    @staticmethod
    def _stored_file(directory):
        if not directory.is_dir():
            return None
        return next((path for path in directory.iterdir()
                     if path.is_file() and not path.is_symlink()), None)

    def describe(self, chat_id, file_id):
        path = self.find(chat_id, file_id)
        return self._describe(chat_id, path) if path else None

    def list(self, chat_id):
        directory = self._chat_directory(chat_id)
        if directory is None or not directory.is_dir():
            return []
        files = [self._stored_file(item) for item in directory.iterdir()
                 if FILE_ID.fullmatch(item.name)]
        return sorted((self._describe(chat_id, path) for path in files if path),
                      key=lambda item: item["ts"])

    def discard(self, chat_id):
        directory = self._chat_directory(chat_id)
        if directory is None or not directory.is_dir():
            return
        try:
            shutil.rmtree(directory)
        except OSError as exc:
            self.logger.warning("Cannot remove shared files for %s: %s", chat_id, exc)
