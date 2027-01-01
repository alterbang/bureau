"""Adattatore Bureau per le operazioni native GitHub Copilot."""

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import uuid
from bisect import bisect_right
from contextlib import closing
from importlib.metadata import PackageNotFoundError
from pathlib import Path

from bureau.core.service_result import LocalizedError, LocalizedProviderError, localized_message

from .commands import parse_chat_command
from .models import SdkChatRequest, nonnegative_number


class CopilotProviderError(RuntimeError):
    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


class CopilotUsageError(RuntimeError):
    """Error reading the native usage database."""


class LocalizedCopilotUsageError(LocalizedError, CopilotUsageError):
    pass


class CopilotBureauAdapter:
    provider_id = "copilot"
    runner_id = "sdk"

    def __init__(
        self, *, manager, native_sessions, read_native_chat, sdk_history_messages,
        chat_rows_by_ids, ensure_chat_import, get_db, run_sdk,
        session_state, session_is_running, read_session_metadata, attach_expired_interaction_status,
        auto_model_response_timestamps, valid_session, write_session_name, logger,
        session_yaml_string, normalized_event_timestamp,
        dispatch_stream, dispatch_stream_async, session_store_db, message_timestamp,
        bureau_database_path, has_database_scope, nonnegative_number,
        copilot_bin, package_version, run_process, available,
    ):
        self._manager = manager
        self.available = available
        self.native_sessions = native_sessions
        self.service_sessions = set()
        self._read_native_chat = read_native_chat
        self.sdk_history_messages = sdk_history_messages
        self.chat_rows_by_ids = chat_rows_by_ids
        self.session_store_db = Path(session_store_db)
        self.bureau_database_path = Path(bureau_database_path)
        self.message_timestamp = message_timestamp
        self.has_database_scope = has_database_scope
        self.nonnegative_number = nonnegative_number
        self.copilot_bin = copilot_bin
        self.package_version = package_version
        self.run_process = run_process
        self._ensure_chat_import = ensure_chat_import
        self.get_db = get_db
        self.run_sdk = run_sdk
        self.session_state = session_state
        self.session_is_running = session_is_running
        self.read_session_metadata = read_session_metadata
        self.attach_expired_interaction_status = attach_expired_interaction_status
        self.auto_model_response_timestamps = auto_model_response_timestamps
        self.valid_session = valid_session
        self.write_session_name = write_session_name
        self.session_yaml_string = session_yaml_string
        self.normalized_event_timestamp = normalized_event_timestamp
        self.dispatch_stream = dispatch_stream
        self.dispatch_stream_async = dispatch_stream_async
        self.logger = logger

    def read_native_chat(self, chat_id, include_messages=True):
        return self._read_native_chat(
            chat_id, include_messages=include_messages,
        )

    def ensure_chat_import(self, db, native_chat):
        return self._ensure_chat_import(db, native_chat)

    @property
    def manager(self):
        return self._manager()

    @property
    def generation(self):
        return self.manager.generation

    def close(self):
        self.manager.close()

    def accepts_request(self, request):
        return isinstance(request, SdkChatRequest)

    def prompt(self, prompt):
        from copilot._jsonrpc import JsonRpcError, ProcessExitedError

        session_id = str(uuid.uuid4())
        self.service_sessions.add(session_id)
        try:
            with tempfile.TemporaryDirectory() as cwd:
                return self.run_sdk(
                    lambda: self.manager.service_prompt(session_id, cwd, prompt),
                    timeout=180,
                )
        except (JsonRpcError, ProcessExitedError) as exc:
            raise RuntimeError(str(exc)) from exc
        finally:
            self.service_sessions.discard(session_id)

    def list_chats(self, db, running_chat_ids, running_job_ids):
        native_chats = [
            chat for chat in self.native_sessions() if chat["id"] not in self.service_sessions
        ]
        native_rows = self.chat_rows_by_ids(db, [chat["id"] for chat in native_chats])
        try:
            usage_by_session = self.read_cli_usage(
                [chat["id"] for chat in native_chats],
            )
        except CopilotUsageError as exc:
            self.logger.warning(
                "Statistiche di utilizzo Copilot non disponibili: %s", exc,
            )
            usage_by_session = {}
        chats = []
        for native_chat in native_chats:
            row = native_rows.get(native_chat["id"])
            if row is None:
                self.ensure_chat_import(db, native_chat)
                row = {
                    "permissions": '["all"]',
                    "model": native_chat["first_model"] or None,
                    "pending_plan": None,
                    "mcp_servers": "[]",
                    "mode": "agent",
                    "tool_permissions": "[]",
                    "working_directory": None,
                    "auto_tier": None,
                    "reasoning_effort": None,
                    "provider": "copilot",
                }
                native_rows[native_chat["id"]] = row
            elif row["model"] is None and native_chat["first_model"]:
                db.execute(
                    "UPDATE chats SET model = ? WHERE id = ? AND model IS NULL",
                    (native_chat["first_model"], native_chat["id"]),
                )
                row["model"] = native_chat["first_model"]
            chats.append({
                "id": native_chat["id"],
                "title": native_chat["title"],
                "created_at": native_chat["created_at"],
                "last_message_at": native_chat["last_message_at"],
                "permissions": json.loads(row["permissions"]),
                "mode": row["mode"],
                "model": row["model"],
                "auto_tier": row["auto_tier"] or "",
                "reasoning_effort": row["reasoning_effort"],
                "usage": usage_by_session.get(native_chat["id"]),
                "pending_plan": bool(row["pending_plan"]),
                "running": native_chat["id"] in running_chat_ids
                    or self.session_is_running(
                        self.session_state() / native_chat["id"],
                    ),
                "job_id": running_job_ids.get(native_chat["id"]),
                "mcp_servers": json.loads(row["mcp_servers"]),
                "tool_permissions": json.loads(row["tool_permissions"]),
                "provider": row["provider"],
                "cwd": row["working_directory"] or native_chat.get("cwd"),
            })
        return chats

    def read_cli_usage(self, session_ids):
        if not session_ids:
            return {}
        usage_by_session = {}
        try:
            uri = self.session_store_db.as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=5)) as usage_db:
                for offset in range(0, len(session_ids), 900):
                    batch = session_ids[offset:offset + 900]
                    placeholders = ",".join("?" for _ in batch)
                    rows = usage_db.execute(
                        "SELECT session_id, SUM(total_nano_aiu) "
                        "FROM assistant_usage_events "
                        f"WHERE session_id IN ({placeholders}) GROUP BY session_id",
                        batch,
                    )
                    for session_id, total_nano_aiu in rows:
                        total_nano_aiu = nonnegative_number(total_nano_aiu)
                        if total_nano_aiu is not None:
                            usage_by_session[session_id] = {
                                "ai_credits": total_nano_aiu / 1_000_000_000,
                            }
        except (OSError, sqlite3.Error) as exc:
            raise CopilotUsageError(
                "database nativo dei consumi non leggibile",
            ) from exc
        return usage_by_session

    def read_local_usage_events(self, query_start, query_end):
        if not self.session_store_db.is_file():
            raise LocalizedCopilotUsageError(
                "provider.copilot.stats.databaseMissing",
            )
        uri = self.session_store_db.as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=5)) as usage_db:
                usage_db.row_factory = sqlite3.Row
                columns = {
                    row["name"] for row in usage_db.execute(
                        "PRAGMA table_info(assistant_usage_events)"
                    )
                }
                required = {"session_id", "created_at", "total_nano_aiu"}
                if not required <= columns:
                    raise LocalizedCopilotUsageError(
                        "provider.copilot.stats.databaseSchema",
                    )
                optional = (
                    "model", "input_tokens", "output_tokens",
                    "cache_read_tokens", "cache_write_tokens",
                )
                selected = [
                    name if name in columns else f"NULL AS {name}"
                    for name in optional
                ]
                rows = usage_db.execute(
                    "SELECT session_id, created_at, total_nano_aiu, "
                    + ", ".join(selected)
                    + " FROM assistant_usage_events "
                    "WHERE created_at >= ? AND created_at < ?",
                    (query_start, query_end),
                ).fetchall()
                return columns, rows
        except CopilotUsageError:
            raise
        except (OSError, sqlite3.Error) as exc:
            raise LocalizedCopilotUsageError(
                "provider.copilot.stats.databaseUnreadable",
            ) from exc

    def capture_rewind_usage_exclusions(self, session_id, boundary_timestamp):
        if not self.session_store_db.is_file():
            return []
        uri = self.session_store_db.as_uri() + "?mode=ro"
        exclusions = []
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=5)) as usage_db:
                columns = {
                    row[1] for row in usage_db.execute(
                        "PRAGMA table_info(assistant_usage_events)"
                    )
                }
                if not columns:
                    return []
                if not {"session_id", "created_at", "total_nano_aiu"} <= columns:
                    raise RuntimeError("schema consumi Copilot non riconosciuto")
                has_cache = {"input_tokens", "cache_read_tokens"} <= columns
                rows = usage_db.execute(
                    "SELECT rowid, created_at, total_nano_aiu, "
                    + ("input_tokens, cache_read_tokens" if has_cache else "NULL, NULL")
                    + " FROM assistant_usage_events WHERE session_id = ?",
                    (session_id,),
                )
                for rowid, created_at, nano_aiu, input_tokens, cached_tokens in rows:
                    timestamp = self.message_timestamp(created_at)
                    if timestamp is None or timestamp < boundary_timestamp:
                        continue
                    exclusions.append({
                        "rowid": rowid,
                        "fingerprint": self.usage_event_fingerprint(
                            created_at, nano_aiu, input_tokens, cached_tokens,
                        ),
                    })
        except sqlite3.Error as exc:
            raise RuntimeError(
                "impossibile verificare i consumi Copilot esistenti"
            ) from exc
        return exclusions

    @staticmethod
    def usage_event_fingerprint(created_at, nano_aiu, input_tokens, cached_tokens):
        payload = json.dumps(
            [created_at, nano_aiu, input_tokens, cached_tokens],
            ensure_ascii=False, separators=(",", ":"), default=str,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def attach_message_usage(self, session_id, messages):
        turns = []
        for index, message in enumerate(messages):
            timestamp = self.message_timestamp(message["ts"])
            if message["role"] == "user" and timestamp is not None:
                turns.append((timestamp, index))
        if not turns:
            return
        if any(
            turns[index][0] < turns[index - 1][0]
            for index in range(1, len(turns))
        ):
            self.logger.warning(
                "Timestamp dei turni Copilot non ordinati: %s", session_id,
            )
            return
        totals = {}
        cache_totals = {}
        timestamps = [turn[0] for turn in turns]
        excluded_usage = {}
        exclusion_query = (
            "SELECT status, result, usage_exclusions FROM chat_rewind_operations "
            "WHERE chat_id = ? AND status IN "
            "('running', 'uncertain', 'succeeded', 'partial')"
        )
        if self.has_database_scope():
            exclusion_rows = self.get_db().execute(
                exclusion_query, (session_id,),
            ).fetchall()
        elif self._bureau_database_path().is_file():
            uri = self._bureau_database_path().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=5)) as metadata_db:
                metadata_db.row_factory = sqlite3.Row
                exclusion_rows = metadata_db.execute(
                    exclusion_query, (session_id,),
                ).fetchall()
        else:
            exclusion_rows = []
        for row in exclusion_rows:
            if row["status"] == "partial":
                try:
                    partial_result = json.loads(row["result"] or "{}")
                except json.JSONDecodeError:
                    self.logger.error(
                        "Risultato rewind non valido: %s", session_id,
                    )
                    continue
                if not partial_result.get("conversation_truncated"):
                    continue
            try:
                exclusions = json.loads(row["usage_exclusions"])
            except (TypeError, json.JSONDecodeError):
                self.logger.error(
                    "Esclusioni consumi rewind non valide per %s", session_id,
                )
                continue
            if isinstance(exclusions, list):
                for item in exclusions:
                    if (
                        isinstance(item, dict)
                        and isinstance(item.get("rowid"), int)
                        and isinstance(item.get("fingerprint"), str)
                    ):
                        excluded_usage[item["rowid"]] = item["fingerprint"]
        uri = self.session_store_db.as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=5)) as usage_db:
                columns = {
                    row[1] for row in usage_db.execute(
                        "PRAGMA table_info(assistant_usage_events)"
                    )
                }
                has_cache = {"input_tokens", "cache_read_tokens"} <= columns
                rows = usage_db.execute(
                    "SELECT rowid, created_at, total_nano_aiu, "
                    + ("input_tokens, cache_read_tokens" if has_cache else "NULL, NULL")
                    + " FROM assistant_usage_events WHERE session_id = ?",
                    (session_id,),
                )
                for rowid, created_at, nano_aiu, input_tokens, cached_tokens in rows:
                    fingerprint = self.usage_event_fingerprint(
                        created_at, nano_aiu, input_tokens, cached_tokens,
                    )
                    if excluded_usage.get(rowid) == fingerprint:
                        continue
                    timestamp = self.message_timestamp(created_at)
                    if timestamp is None:
                        continue
                    turn = bisect_right(timestamps, timestamp) - 1
                    if turn < 0:
                        continue
                    amount = self.nonnegative_number(nano_aiu)
                    if amount is not None:
                        totals[turn] = totals.get(turn, 0) + amount
                    if has_cache:
                        inputs = self.nonnegative_number(input_tokens)
                        cached = self.nonnegative_number(cached_tokens)
                        if (
                            inputs is None or cached is None or cached > inputs
                        ):
                            cache_totals[turn] = None
                        elif cache_totals.get(turn, (0, 0)) is not None:
                            previous_input, previous_cached = cache_totals.get(
                                turn, (0, 0),
                            )
                            cache_totals[turn] = (
                                previous_input + inputs, previous_cached + cached,
                            )
        except sqlite3.Error as exc:
            self.logger.warning(
                "Crediti per turno Copilot non leggibili: %s", exc,
            )
            return
        for turn in totals.keys() | cache_totals.keys():
            start = turns[turn][1]
            end = turns[turn + 1][1] if turn + 1 < len(turns) else len(messages)
            bot = next(
                (message for message in reversed(messages[start:end])
                 if message["role"] == "bot"),
                None,
            )
            if bot is not None:
                usage = {}
                if turn in totals:
                    usage["ai_credits"] = totals[turn] / 1_000_000_000
                cache = cache_totals.get(turn)
                if cache and cache[0] > 0:
                    usage["cached_percent"] = 100 * cache[1] / cache[0]
                if usage:
                    bot["usage"] = usage

    def _bureau_database_path(self):
        return self.bureau_database_path

    def history(self, chat_id, working_directory=None):
        active_turn = any(
            turn.request.chat_id == chat_id for turn in self.manager.turns.values()
        )
        events_path = self.session_state() / chat_id / "events.jsonl"
        native_chat = (
            self.read_native_chat(chat_id)
            if not active_turn and events_path.is_file()
            else None
        )
        db = self.get_db()
        if native_chat is None:
            stored_chat = db.execute(
                "SELECT title, created_at FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
            if stored_chat:
                try:
                    events = self.run_sdk(
                        lambda: self.manager.get_session_events(chat_id), timeout=60,
                    )
                    native_chat = {
                        "id": chat_id,
                        "title": stored_chat["title"],
                        "created_at": stored_chat["created_at"],
                        "last_message_at": stored_chat["created_at"],
                        "messages": self.sdk_history_messages(chat_id, events),
                        "first_model": None,
                    }
                except (OSError, RuntimeError, TimeoutError, ImportError) as exc:
                    self.logger.exception("Impossibile leggere la cronologia Copilot %s", chat_id)
                    raise LocalizedProviderError(
                        "api.chat.historyUnavailable", status_code=503,
                    ) from exc
        if native_chat is None:
            raise LocalizedProviderError("api.chat.notFound", status_code=404)
        self.ensure_chat_import(db, native_chat)
        chat_row = db.execute(
            "SELECT pending_plan FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        messages = native_chat["messages"]
        self.attach_expired_interaction_status(db, chat_id, messages)
        auto_model_timestamps = self.auto_model_response_timestamps(db, chat_id)
        for message in messages:
            message["auto_model"] = (
                message["role"] != "user" and message["ts"] in auto_model_timestamps
            )
        if chat_row["pending_plan"]:
            last_bot = next(
                (index for index in range(len(messages) - 1, -1, -1)
                 if messages[index]["role"] == "bot"),
                None,
            )
            if last_bot is not None:
                messages[last_bot]["role"] = "plan"
        db.commit()
        return messages

    def autoname_messages(self, chat_id):
        chat = self.read_native_chat(chat_id)
        if chat is None:
            raise LookupError("chat non trovata o senza cronologia")
        return chat["messages"]

    def create_chat(self, working_directory):
        return str(uuid.uuid4())

    def persist_chat(self, db, chat_id, working_directory, created_at):
        db.execute(
            "INSERT INTO chats (id, title, created_at, working_directory, provider, permissions, mode) "
            "VALUES (?, 'Sessione Copilot', ?, ?, 'copilot', '[\"all\"]', 'agent')",
            (chat_id, created_at, working_directory),
        )
        db.commit()

    def notification_metadata(self, chat_id):
        chat = self.read_native_chat(chat_id, include_messages=False)
        if chat is None:
            raise RuntimeError("sessione Copilot non disponibile")
        return {"title": chat["title"], "cwd": chat.get("cwd")}

    def rename(self, chat_id, title):
        native_chat = self.read_native_chat(chat_id, include_messages=False)
        if native_chat is None:
            raise LocalizedProviderError("api.chat.notFound", status_code=404)
        try:
            self.write_session_name(chat_id, title, user_named=True)
        except (OSError, UnicodeDecodeError) as exc:
            raise LocalizedProviderError(
                "api.chat.renameFailed", status_code=500,
            ) from exc
        db = self.get_db()
        self.ensure_chat_import(db, native_chat)
        db.commit()

    def delete_session(self, chat_id):
        if not self.valid_session(chat_id):
            raise LocalizedProviderError("api.chat.notFound", status_code=404)
        native_chat = self.read_native_chat(chat_id, include_messages=False)
        if native_chat is None:
            raise LocalizedProviderError("api.chat.notFound", status_code=404)
        session_path = self.session_state() / chat_id
        if session_path.resolve().parent != self.session_state().resolve():
            raise LocalizedProviderError("provider.copilot.error.invalidSessionPath", status_code=400)
        if self.session_is_running(session_path):
            raise LocalizedProviderError("provider.copilot.error.sessionBusy", status_code=409)
        try:
            self.run_sdk(lambda: self.manager.delete_session(chat_id), timeout=30)
        except (OSError, RuntimeError, TimeoutError, ImportError) as exc:
            raise LocalizedProviderError(
                "api.chat.deleteFailed", status_code=503,
            ) from exc
        self.get_db().execute(
            "DELETE FROM auto_model_responses WHERE chat_id = ?", (chat_id,),
        )

    def list_models(self):
        return self.model_catalog()["models"]

    parse_chat_command = staticmethod(parse_chat_command)

    def composer_commands(self, directory):
        return self.run_sdk(lambda: self.manager.list_commands(directory), timeout=12)

    def model_catalog(self):
        models = self.run_sdk(self.manager.list_models, timeout=30)
        model_ids = list(dict.fromkeys(
            model.id for model in models
            if isinstance(getattr(model, "id", None), str)
            and re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", model.id)
        ))
        if not model_ids:
            raise RuntimeError("elenco modelli di Copilot SDK vuoto")
        if "auto" not in model_ids:
            model_ids.insert(0, "auto")
        options = {}
        for model in models:
            if model.id not in model_ids or model.id in options:
                continue
            options[model.id] = {
                "name": getattr(model, "name", model.id),
                "supported_reasoning_efforts": [
                    effort for effort in (
                        getattr(model, "supported_reasoning_efforts", None) or []
                    )
                    if isinstance(effort, str)
                    and re.fullmatch(r"[a-zA-Z0-9._-]{1,32}", effort)
                ],
                "default_reasoning_effort": getattr(
                    model, "default_reasoning_effort", None,
                ),
            }
        return {
            "reply": localized_message("command.model.loaded"), "models": model_ids,
            "model_options": options, "reasoning_available": True,
        }

    def is_busy(self, chat_id):
        return (
            chat_id in self.manager.active or chat_id in self.manager.blocked_sessions
            or self.session_is_running(self.session_state() / chat_id)
        )

    def active_directories(self):
        try:
            session_dirs = list(self.session_state().iterdir())
        except FileNotFoundError:
            # Copilot creates this directory on first use: no directory, no sessions.
            return []
        directories = (
            self.read_session_metadata(path).get("cwd") for path in session_dirs
            if path.is_dir() and self.session_is_running(path)
        )
        return [directory for directory in directories if directory]

    def copy_details(self, chat_id, fallback_cwd):
        chat = self.read_native_chat(chat_id, include_messages=False)
        if chat is None:
            raise LocalizedProviderError("api.chat.notFound", status_code=404)
        return fallback_cwd or chat.get("cwd"), chat["title"]

    def copy_session(self, chat_id, source_directory, target_directory, title):
        return self.run_sdk(
            lambda: self.manager.fork_session(
                chat_id, str(target_directory), title,
            ),
            timeout=90,
        )

    def transfer_session(self, chat_id, directory, title):
        # Copilot cannot resume the staging copy in a missing directory.
        if not directory.is_dir():
            directory = Path(self.session_state()).resolve()
        return self.copy_session(chat_id, directory, directory, title)

    def transfer_transcript_path(self, chat_id):
        return self.session_state() / chat_id / "events.jsonl"

    @staticmethod
    def validate_transfer_transcript(transcript):
        if not isinstance(transcript, bytes) or not transcript:
            raise ValueError("cronologia nativa vuota")
        found = False
        for line in transcript.splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            if not isinstance(entry, dict):
                raise ValueError("cronologia nativa non valida")
            found = True
        if not found:
            raise ValueError("cronologia nativa vuota")
        return transcript

    def receive_transfer(self, chat_id, title, transcript, directory, created_at):
        self.validate_transfer_transcript(transcript)
        session_root = Path(self.session_state()).resolve()
        session_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        session_dir = session_root / chat_id
        if (
            not self.valid_session(chat_id) or session_dir.exists()
            or session_dir.resolve().parent != session_root
        ):
            raise FileExistsError("la chat è già presente o non valida")
        session_dir.mkdir(mode=0o700)
        try:
            os.chmod(session_dir, 0o700)
            events_path = session_dir / "events.jsonl"
            with events_path.open("xb") as events_file:
                events_file.write(transcript)
            os.chmod(events_path, 0o600)
            workspace_path = session_dir / "workspace.yaml"
            workspace_path.write_text(
                f"id: {chat_id}\n"
                f"name: {self.session_yaml_string(title)}\n"
                "user_named: true\n"
                f"cwd: {self.session_yaml_string(str(directory))}\n"
                f"created_at: {self.normalized_event_timestamp(created_at)}\n"
                f"updated_at: {self.normalized_event_timestamp(created_at)}\n",
                encoding="utf-8", newline="\n",
            )
            os.chmod(workspace_path, 0o600)
        except BaseException:
            for path in (session_dir / "events.jsonl", session_dir / "workspace.yaml"):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    self.logger.exception(
                        "Impossibile rimuovere un file di trasferimento Copilot",
                    )
            try:
                session_dir.rmdir()
            except OSError:
                self.logger.exception(
                    "Impossibile rimuovere la directory di trasferimento Copilot",
                )
            raise
        return session_dir

    def rollback_transfer_import(self, session_dir):
        root = Path(self.session_state()).resolve()
        original = Path(session_dir)
        target = original.resolve()
        if (
            original.is_symlink() or original.parent.resolve() != root
            or target.parent != root or not self.valid_session(target.name)
        ):
            raise ValueError("directory trasferimento Copilot non valida")
        for name in ("events.jsonl", "workspace.yaml"):
            (target / name).unlink(missing_ok=True)
        target.rmdir()

    def remove_transfer_staging(self, chat_id, directory):
        self.run_sdk(lambda: self.manager.delete_session(chat_id), timeout=30)

    def list_rewind_points(self, chat_id):
        return self.manager.list_rewind_points(chat_id)

    def preview_rewind(self, chat_id, event_id):
        return self.manager.preview_rewind(chat_id, event_id)

    def rewind_session(self, chat_id, event_id, mode):
        return self.manager.rewind_session(chat_id, event_id, mode)

    def steer_turn(self, job_id, request_id, guidance):
        return self.manager.steer_turn(job_id, request_id, guidance)

    def abort_turn(self, job_id):
        return self.manager.abort_turn(job_id)

    def account_statistics(self):
        return self.manager.get_account_statistics()

    def usage_status(self, chat_id):
        return {"context": self.manager.context_usage.get(chat_id)}

    def session_statistics(self, session_id):
        return self.manager.get_session_statistics(session_id)

    def model_prices(self):
        return self.manager.list_model_prices()

    def auto_tiers(self):
        metadata = self.run_sdk(self.manager.list_auto_tiers, timeout=60)
        if metadata is None:
            return None
        tiers = []
        for tier in metadata.tiers:
            if (
                tier.status.picker_visible is False
                or not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", tier.id)
            ):
                continue
            promo = tier.billing.promo if tier.billing else None
            tiers.append({
                "id": tier.id,
                "name": tier.display_name,
                "description": tier.description,
                "type": tier.type,
                "fusion_tier": tier.fusion_tier,
                "enabled": tier.status.enabled,
                "message": tier.status.message,
                "discount_percent": (
                    promo.discount_percent
                    if promo and promo.discount_percent else None
                ),
            })
        return {
            "default_tier": metadata.default_tier,
            "tiers": tiers,
        }

    def cli_version(self):
        try:
            result = self.run_process(
                [self.copilot_bin, "--no-auto-update", "--version"],
                capture_output=True, text=True, encoding="utf-8", timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            self.logger.exception("Impossibile verificare il runtime SDK")
            return None
        match = re.search(
            r"\bGitHub Copilot CLI\s+(\d+(?:\.\d+)+)", result.stdout,
        )
        if result.returncode or not match:
            return None
        return match.group(1)

    def sdk_status(self, cli_version=None):
        try:
            self.package_version("microsoft-copilot-sdk")
        except PackageNotFoundError:
            return None, localized_message("provider.copilot.status.sdkMissing")
        if cli_version is None:
            cli_version = self.cli_version()
        elif callable(cli_version):
            cli_version = cli_version()
        if cli_version is None:
            return None, localized_message("provider.copilot.status.versionUnavailable")
        return cli_version, self.manager.failure

    def stream(self, provider, args, prompt, chat_id, model, plan, attachments,
               *, auto_model=False):
        return self.dispatch_stream(
            provider, args, prompt, chat_id, model, plan, attachments,
            auto_model=auto_model,
        )

    def stream_async(self, provider, args, prompt, chat_id, model, plan, attachments,
                     *, job_id, auto_model=False):
        return self.dispatch_stream_async(
            provider, args, prompt, chat_id, model, plan, attachments,
            job_id=job_id, auto_model=auto_model,
        )
