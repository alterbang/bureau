"""Management of native Copilot skills and plugins."""

import json
import os
import subprocess
from urllib.parse import urlparse

from bureau.core.service_result import localized_message


class SkillManagementService:
    def __init__(self, *, copilot_bin, run_process, logger):
        self.copilot_bin = copilot_bin
        self.run_process = run_process
        self.logger = logger

    @staticmethod
    def _error(message, status):
        return {"error": message}, status

    def list_skills_and_plugins(self):
        result = {}
        for key, command in (("skills", "skill"), ("plugins", "plugin")):
            try:
                output = self.run_process(
                    [self.copilot_bin(), command, "list", "--json"],
                    capture_output=True, text=True, encoding="utf-8", timeout=15,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                self.logger.error("Impossibile elencare %s: %s", key, exc)
                return self._error(localized_message("api.skills.listFailed"), 500)
            if output.returncode:
                self.logger.error("Elenco %s fallito: %s", key, output.stderr)
                return self._error(localized_message("api.skills.listFailed"), 500)
            try:
                entries = json.loads(output.stdout)
                if not isinstance(entries, list):
                    raise ValueError("formato inatteso")
                result[key] = [
                    {
                        "name": entry.get("name"),
                        "description": entry.get("description", ""),
                        "source": entry.get("source", ""),
                        "enabled": entry.get("enabled", True),
                        "removable": (
                            key == "skills"
                            and entry.get("source") == "personal-copilot"
                        ),
                    }
                    for entry in entries
                    if isinstance(entry, dict)
                    and isinstance(entry.get("name"), str)
                ]
            except ValueError as exc:
                self.logger.error("Elenco %s non valido: %s", key, exc)
                return self._error(localized_message("api.skills.invalidList"), 500)
        return result, 200

    def add_skill(self, data):
        if not isinstance(data, dict):
            return self._error(localized_message("api.skills.invalidRequest"), 400)
        source = data.get("source")
        if (
            not isinstance(source, str)
            or not source.strip()
            or len(source) > 2048
            or any(ord(char) < 32 or ord(char) == 127 for char in source)
        ):
            return self._error(localized_message("api.skills.invalidSource"), 400)
        source = source.strip()
        if source.startswith("https://"):
            try:
                parsed = urlparse(source)
                skill_path = parsed.path.lower()
                if (
                    not parsed.hostname or parsed.username is not None
                    or parsed.password is not None
                    or not (
                        skill_path.endswith("/skill.md")
                        or skill_path == "skill.md"
                    )
                    or parsed.fragment
                ):
                    raise ValueError("URL skill non valido")
                parsed.port
            except ValueError:
                return self._error(
                    localized_message("api.skills.invalidUrl"),
                    400,
                )
        elif source.startswith("~/"):
            source = os.path.expanduser(source)
        elif not os.path.isabs(source):
            return self._error(
                localized_message("api.skills.absolutePathRequired"),
                400,
            )
        if not source.startswith("https://") and not os.path.isabs(source):
            return self._error(localized_message("api.skills.invalidPath"), 400)
        try:
            result = self.run_process(
                [self.copilot_bin(), "skill", "add", source],
                capture_output=True, text=True, encoding="utf-8", timeout=120,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            self.logger.error("Tempo scaduto durante l'aggiunta della skill")
            return self._error(
                localized_message("api.skills.addTimeout"), 504,
            )
        except (OSError, subprocess.SubprocessError):
            self.logger.exception(
                "Impossibile avviare l'aggiunta della skill",
            )
            return self._error(
                localized_message("api.skills.addStartFailed"), 500,
            )
        if result.returncode:
            error = (
                result.stderr.strip() or result.stdout.strip()
                or localized_message("api.skills.addFailed")
            )
            self.logger.error(
                "Comando Copilot skill add fallito (codice %s)",
                result.returncode,
            )
            return self._error(error, 500)
        return {"ok": True}, 200

    def remove_skill(self, data):
        if not isinstance(data, dict):
            return self._error(localized_message("api.skills.invalidRequest"), 400)
        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 512:
            return self._error(localized_message("api.skills.invalidName"), 400)
        entries, status = self.list_skills_and_plugins()
        if status != 200:
            return entries, status
        entry = next(
            (item for item in entries["skills"] if item["name"] == name),
            None,
        )
        if entry is None:
            return self._error(localized_message("api.skills.notFound"), 404)
        if entry["source"] != "personal-copilot":
            return self._error(
                localized_message("api.skills.personalOnly"),
                403,
            )
        try:
            result = self.run_process(
                [self.copilot_bin(), "skill", "remove", name],
                capture_output=True, text=True, encoding="utf-8", timeout=30,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired:
            self.logger.error("Tempo scaduto durante la rimozione della skill")
            return self._error(
                localized_message("api.skills.removeTimeout"), 504,
            )
        except (OSError, subprocess.SubprocessError):
            self.logger.exception(
                "Impossibile avviare la rimozione della skill",
            )
            return self._error(
                localized_message("api.skills.removeStartFailed"), 500,
            )
        if result.returncode:
            error = (
                result.stderr.strip() or result.stdout.strip()
                or localized_message("api.skills.removeFailed")
            )
            self.logger.error(
                "Comando Copilot skill remove fallito (codice %s)",
                result.returncode,
            )
            return self._error(error, 500)
        updated, status = self.list_skills_and_plugins()
        if status != 200:
            return updated, status
        if any(item["name"] == name for item in updated["skills"]):
            self.logger.error("Copilot non ha rimosso la skill %s", name)
            return self._error(
                localized_message("api.skills.stillInstalled", {"name": name}), 500,
            )
        return {"ok": True}, 200

    def update_state(self, data):
        data = data or {}
        kind = data.get("kind")
        name = data.get("name")
        enabled = data.get("enabled")
        if (
            not isinstance(kind, str)
            or kind not in {"skills", "plugins"}
            or not isinstance(name, str)
            or not name.strip()
            or len(name) > 512
            or not isinstance(enabled, bool)
        ):
            return self._error(localized_message("api.skills.invalidState"), 400)
        entries, status = self.list_skills_and_plugins()
        if status != 200:
            return entries, status
        entry = next(
            (item for item in entries[kind] if item["name"] == name), None,
        )
        if entry is None:
            return self._error(localized_message("api.skills.itemNotFound"), 404)
        if entry["enabled"] is enabled:
            return {"ok": True, "enabled": enabled}, 200
        command = "skill" if kind == "skills" else "plugin"
        action = "enable" if enabled else "disable"
        try:
            result = self.run_process(
                [self.copilot_bin(), command, action, name],
                capture_output=True, text=True, encoding="utf-8", timeout=15,
            )
        except (OSError, subprocess.SubprocessError):
            self.logger.exception("Impossibile %s %s %s", action, command, name)
            return self._error(localized_message(
                "api.skills.actionFailed", {"action": action, "command": command},
            ), 500)
        if result.returncode:
            self.logger.error(
                "Comando Copilot %s %s fallito: %s",
                action, command, result.stderr.strip(),
            )
            return self._error(
                result.stderr.strip() or localized_message(
                    "api.skills.actionFailed", {"action": action, "command": command},
                ),
                500,
            )
        updated, status = self.list_skills_and_plugins()
        if status != 200:
            return updated, status
        updated_entry = next(
            (item for item in updated[kind] if item["name"] == name), None,
        )
        if updated_entry is None or updated_entry["enabled"] is not enabled:
            self.logger.error(
                "Copilot non ha applicato lo stato %s a %s %s",
                enabled, command, name,
            )
            return self._error(
                localized_message("api.skills.stateUnchanged", {"name": name}), 500,
            )
        return {"ok": True, "enabled": enabled}, 200
