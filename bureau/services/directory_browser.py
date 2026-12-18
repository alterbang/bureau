"""Restricted browsing of directories available for a chat."""

from pathlib import Path

from bureau.core.service_result import localized_message


class DirectoryBrowserService:
    def __init__(
        self, *, get_db, valid_session_id, read_session_metadata,
        session_state_dir, home=None, cwd=None,
    ):
        self.get_db = get_db
        self.valid_session_id = valid_session_id
        self.read_session_metadata = read_session_metadata
        self.session_state_dir = Path(session_state_dir)
        self.home = home or Path.home
        self.cwd = cwd or Path.cwd

    @staticmethod
    def _error(message, status):
        return {"error": message}, status

    def browse(self, *, purpose, chat_id, selected_chat_id, requested_path):
        if purpose is not None:
            return self._error(localized_message("directory.invalidPicker"), 400)
        if chat_id is not None and (
            not self.valid_session_id(chat_id) or chat_id != selected_chat_id
        ):
            return self._error(localized_message("command.invalidSelectedChat"), 400)

        candidates = [
            ("directory.root.home", self.home()),
            ("directory.root.server", self.cwd()),
        ]
        if chat_id:
            row = self.get_db().execute(
                "SELECT working_directory FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
            state_directory = self.session_state_dir / chat_id
            metadata_cwd = (
                self.read_session_metadata(state_directory).get("cwd")
                if state_directory.is_dir() else None
            )
            chat_directory = (
                row["working_directory"] if row and row["working_directory"]
                else metadata_cwd or str(self.cwd())
            )
            candidates.append(
                ("directory.root.chat", Path(chat_directory).expanduser()),
            )

        roots = []
        initial_directory = None
        seen_roots = set()
        for label, candidate in candidates:
            try:
                root = candidate.resolve(strict=True)
            except (OSError, RuntimeError, ValueError):
                continue
            if not root.is_dir():
                continue
            if label == "directory.root.chat":
                initial_directory = root
            if root not in seen_roots:
                roots.append({
                    "label": localized_message(label),
                    "path": str(root),
                })
                seen_roots.add(root)
        if not roots:
            return self._error(localized_message("directory.noRoots"), 503)

        if requested_path is None:
            current = initial_directory or Path(roots[0]["path"])
        else:
            if (
                not requested_path or len(requested_path) > 4096
                or "\x00" in requested_path
            ):
                return self._error(localized_message("command.cwd.invalid"), 400)
            try:
                current = Path(requested_path).expanduser().resolve(strict=True)
            except (OSError, RuntimeError, ValueError):
                return self._error(
                    localized_message("command.cwd.inaccessible"), 404,
                )
            if not current.is_dir():
                return self._error(
                    localized_message("command.cwd.notDirectory"), 400,
                )
            if not any(
                current.is_relative_to(Path(root["path"])) for root in roots
            ):
                return self._error(
                    localized_message("directory.outsideRoots"), 403,
                )

        parent = current.parent
        parent_path = (
            str(parent)
            if parent != current and any(
                parent.is_relative_to(Path(root["path"])) for root in roots
            )
            else None
        )
        try:
            directories = []
            for child in current.iterdir():
                try:
                    resolved_child = child.resolve(strict=True)
                    if (
                        resolved_child.is_dir()
                        and any(
                            resolved_child.is_relative_to(Path(root["path"]))
                            for root in roots
                        )
                    ):
                        directories.append({
                            "name": child.name,
                            "path": str(resolved_child),
                        })
                except (OSError, RuntimeError, ValueError):
                    continue
        except OSError:
            return self._error(localized_message("directory.inaccessible"), 403)
        directories.sort(key=lambda item: (
            item["name"].casefold(), item["name"],
        ))
        return {
            "current": str(current),
            "parent": parent_path,
            "roots": roots,
            "directories": directories,
        }, 200
