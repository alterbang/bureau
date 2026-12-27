"""Reading and comparing versions of Bureau components."""

import json
import re
import shutil
import subprocess
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from bureau.core.service_result import localized_message


class VersionService:
    def __init__(self, service_directory: Path):
        self.service_directory = Path(service_directory)
        self.compatibility_file = self.service_directory / "compatibility.json"
        self.constraints_file = self.service_directory / "constraints.txt"

    @staticmethod
    def package_version(package_name):
        try:
            return version(package_name)
        except PackageNotFoundError:
            return None

    def load_compatibility(self):
        with self.compatibility_file.open(encoding="utf-8") as file:
            compatibility = json.load(file)
        if not isinstance(compatibility, dict) or not isinstance(compatibility.get("cli"), dict):
            raise ValueError("formato compatibility.json non valido")
        if any(key not in compatibility["cli"] for key in ("copilot", "claude", "codex", "agy")):
            raise ValueError("compatibility.json non contiene tutte le CLI")
        if any(value is not None and not isinstance(value, str)
               for value in compatibility["cli"].values()):
            raise ValueError("versione CLI non valida in compatibility.json")
        return compatibility

    def read_constraint_version(self, package_name):
        versions = {}
        with self.constraints_file.open(encoding="utf-8") as file:
            for line in file:
                match = re.fullmatch(r"\s*([A-Za-z0-9_.-]+)==([^\s;]+)\s*", line)
                if match:
                    normalized = re.sub(r"[-_.]+", "-", match.group(1)).casefold()
                    versions[normalized] = match.group(2)
        normalized_name = re.sub(r"[-_.]+", "-", package_name).casefold()
        return versions.get(normalized_name)

    @staticmethod
    def compare(installed, verified, error=None):
        if error:
            status = "errore"
        elif installed is None:
            status = "assente"
        elif verified is None:
            status = "non_registrata"
        else:
            status = "uguale" if installed == verified else "diversa"
        return {
            "installed": installed,
            "verified": verified,
            "status": status,
            "error": error,
        }

    @staticmethod
    def version_key(value):
        """Return a SemVer precedence key, or None if the version is not comparable."""
        match = re.fullmatch(
            r"(\d+(?:\.\d+){1,3})(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?", value,
        )
        if not match:
            return None
        numbers = [int(part) for part in match.group(1).split(".")]
        numbers += [0] * (4 - len(numbers))
        prerelease = match.group(2)
        identifiers = [
            (0, int(part), "") if part.isdigit() else (1, 0, part)
            for part in (prerelease or "").split(".")
        ]
        return numbers, prerelease is None, identifiers

    def compare_cli(self, installed, verified, error=None):
        """Compare CLI versions, telling newer installations from older ones."""
        result = self.compare(installed, verified, error)
        if result["status"] == "diversa":
            installed_key = self.version_key(installed)
            verified_key = self.version_key(verified)
            if installed_key and verified_key:
                if installed_key == verified_key:
                    result["status"] = "uguale"
                else:
                    result["status"] = (
                        "piu_nuova" if installed_key > verified_key else "piu_vecchia"
                    )
        return result

    @staticmethod
    def detect_cli_version(command, *options):
        if not command or not (Path(command).is_file() or shutil.which(command)):
            return None, None
        try:
            result = subprocess.run(
                [command, *options, "--version"], capture_output=True, text=True,
                encoding="utf-8", timeout=10,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return None, localized_message(
                "api.versions.executionFailed", {"error": str(exc)},
            )
        if result.returncode:
            return None, localized_message(
                "api.versions.exitCode", {"code": result.returncode},
            )
        output = "\n".join(value for value in (result.stdout, result.stderr) if value)
        match = re.search(r"\b\d+(?:\.\d+){1,3}(?:[-+][0-9A-Za-z.-]+)?\b", output)
        if not match:
            return None, localized_message("api.versions.invalidOutput")
        return match.group(0), None

    def components(
        self, cli_commands, sdk_packages, read_database_schema,
        active_providers=None,
    ):
        compatibility = self.load_compatibility()
        sdk_provider = {
            "microsoft-copilot-sdk": "copilot",
            "claude-agent-sdk": "claude",
        }
        sdk_verified = {
            name: self.read_constraint_version(name) for name in sdk_packages
        }
        components = {}
        cli_provider = {
            "copilot": "copilot",
            "claude": "claude",
            "codex": "codex",
            "agy": "antigravity",
        }
        for name, command in cli_commands.items():
            if (
                active_providers is not None
                and cli_provider.get(name) not in active_providers
            ):
                components[name] = {
                    "installed": None,
                    "verified": compatibility["cli"][name],
                    "status": "disattivato",
                    "error": None,
                }
                continue
            installed, error = self.detect_cli_version(*command)
            components[name] = self.compare_cli(
                installed, compatibility["cli"][name], error,
            )
        for name in sdk_packages:
            if (
                active_providers is not None
                and sdk_provider.get(name) not in active_providers
            ):
                components[name] = {
                    "installed": None,
                    "verified": sdk_verified[name],
                    "status": "disattivato",
                    "error": None,
                }
                continue
            components[name] = self.compare(
                self.package_version(name), sdk_verified[name],
            )
        return {
            "components": components,
            "database_schema": read_database_schema(),
        }
