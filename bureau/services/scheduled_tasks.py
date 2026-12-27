"""Prompts run at set times, each in a new chat."""

import asyncio
import json
import re
import sqlite3
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from bureau.core.service_result import localized_message

TICK_SECONDS = 20
CATCH_UP_SECONDS = 7 * 24 * 3600
RUNS_KEPT = 50
RUNS_SHOWN = 10
TIME = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
WEEKDAYS = frozenset(range(5))


def next_run(schedule, after):
    """First timestamp later than the given one, in the server's local time."""
    start = datetime.fromtimestamp(after)
    hours, minutes = (int(part) for part in schedule["time"].split(":"))
    if schedule["kind"] == "hourly":
        candidate = start.replace(minute=minutes, second=0, microsecond=0)
        # Real hours, so a clock change neither repeats nor skips more than one.
        timestamp = candidate.timestamp()
        return timestamp if timestamp > after else timestamp + 3600
    for days in range(9):
        candidate = (start + timedelta(days=days)).replace(
            hour=hours, minute=minutes, second=0, microsecond=0,
        )
        if schedule["kind"] == "weekdays" and candidate.weekday() not in WEEKDAYS:
            continue
        if schedule["kind"] == "weekly" and candidate.weekday() != schedule["weekday"]:
            continue
        if candidate.timestamp() > after:
            return candidate.timestamp()
    raise ValueError("schedule without a next run")


class ScheduledTaskService:
    def __init__(
        self, *, database_scope, get_db, provider_registry, create_chat, submit, logger,
        clock=time.time,
    ):
        self.database_scope = database_scope
        self.get_db = get_db
        self.provider_registry = provider_registry
        self.create_chat = create_chat
        self.submit = submit
        self.logger = logger
        self.clock = clock
        self.task = None

    # Validation

    def _validated(self, data):
        """Clean fields, or the catalog key of the first problem."""
        if not isinstance(data, dict):
            return "schedule.invalid"
        name, prompt = data.get("name"), data.get("prompt")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
            return "schedule.invalidName"
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 50000:
            return "schedule.invalidPrompt"
        definition = (
            self.provider_registry.definition(data["provider"])
            if isinstance(data.get("provider"), str) else None
        )
        if definition is None or data.get("mode") not in definition.modes:
            return "schedule.invalidProvider"
        model = data.get("model") or "auto"
        if not isinstance(model, str) or not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", model):
            return "schedule.invalidProvider"
        directory = None
        if "working_directory" in definition.capabilities:
            directory = data.get("directory")
            try:
                path = Path(directory.strip()).expanduser()
                if not path.is_absolute() or not path.resolve(strict=True).is_dir():
                    return "schedule.invalidDirectory"
                directory = str(path.resolve())
            except (AttributeError, OSError, RuntimeError, ValueError):
                return "schedule.invalidDirectory"
        schedule = data.get("schedule")
        if (
            not isinstance(schedule, dict)
            or schedule.get("kind") not in {"hourly", "daily", "weekdays", "weekly"}
            or not isinstance(schedule.get("time"), str) or not TIME.fullmatch(schedule["time"])
            or (schedule["kind"] == "weekly" and (
                type(schedule.get("weekday")) is not int or not 0 <= schedule["weekday"] <= 6
            ))
        ):
            return "schedule.invalidTime"
        clean = {"kind": schedule["kind"], "time": schedule["time"]}
        if schedule["kind"] == "weekly":
            clean["weekday"] = schedule["weekday"]
        return {
            "name": name.strip(), "prompt": prompt.strip(), "provider": definition.id,
            "model": model, "mode": data["mode"], "directory": directory, "schedule": clean,
        }

    @staticmethod
    def _error(key, status):
        return {"error": localized_message(key)}, status

    def _row(self, db, task_id):
        return db.execute("SELECT * FROM scheduled_tasks WHERE id = ?", (task_id,)).fetchone()

    # Requests

    def list_tasks(self):
        db = self.get_db()
        tasks = []
        for row in db.execute("SELECT * FROM scheduled_tasks ORDER BY created_at"):
            runs = db.execute(
                "SELECT r.chat_id, r.started_at, r.status, r.error, j.status AS job_status, "
                "c.id AS known_chat FROM scheduled_runs r "
                "LEFT JOIN chat_jobs j ON j.id = r.job_id LEFT JOIN chats c ON c.id = r.chat_id "
                "WHERE r.task_id = ? ORDER BY r.started_at DESC, r.rowid DESC LIMIT ?",
                (row["id"], RUNS_SHOWN),
            ).fetchall()
            tasks.append({
                **{key: row[key] for key in (
                    "id", "name", "prompt", "provider", "model", "mode", "directory", "next_run_at",
                )},
                "schedule": json.loads(row["schedule"]), "enabled": bool(row["enabled"]),
                "runs": [{
                    # A deleted chat takes its job along: only the start is known.
                    "status": run["job_status"] or run["status"],
                    "started_at": run["started_at"],
                    "chat_id": run["known_chat"],
                    "error": json.loads(run["error"]) if run["error"] else None,
                } for run in runs],
            })
        return {"tasks": tasks}, 200

    def save(self, data, task_id=None):
        fields = self._validated(data)
        if isinstance(fields, str):
            return self._error(fields, 400)
        db = self.get_db()
        now = self.clock()
        values = {**fields, "schedule": json.dumps(fields["schedule"])}
        if task_id is None:
            values.update(
                id=str(uuid.uuid4()), enabled=1, created_at=now,
                next_run_at=next_run(fields["schedule"], now),
            )
            db.execute(
                f"INSERT INTO scheduled_tasks ({', '.join(values)}) "
                f"VALUES ({', '.join('?' for _ in values)})", tuple(values.values()),
            )
        else:
            row = self._row(db, task_id)
            if row is None:
                return self._error("schedule.notFound", 404)
            values["next_run_at"] = next_run(fields["schedule"], now) if row["enabled"] else None
            db.execute(
                f"UPDATE scheduled_tasks SET {', '.join(f'{key} = ?' for key in values)} "
                "WHERE id = ?", (*values.values(), task_id),
            )
        db.commit()
        return {"id": task_id or values["id"]}, 200

    def set_enabled(self, task_id, enabled):
        if type(enabled) is not bool:
            return self._error("schedule.invalid", 400)
        db = self.get_db()
        row = self._row(db, task_id)
        if row is None:
            return self._error("schedule.notFound", 404)
        db.execute(
            "UPDATE scheduled_tasks SET enabled = ?, next_run_at = ? WHERE id = ?",
            (int(enabled), next_run(json.loads(row["schedule"]), self.clock())
             if enabled else None, task_id),
        )
        db.commit()
        return {"ok": True}, 200

    def delete(self, task_id):
        db = self.get_db()
        if self._row(db, task_id) is None:
            return self._error("schedule.notFound", 404)
        db.execute("DELETE FROM scheduled_runs WHERE task_id = ?", (task_id,))
        db.execute("DELETE FROM scheduled_tasks WHERE id = ?", (task_id,))
        db.commit()
        return {"ok": True}, 200

    def run_now(self, task_id):
        row = self._row(self.get_db(), task_id)
        if row is None:
            return self._error("schedule.notFound", 404)
        run = self._run(row)
        if run["error"]:
            return {"error": run["error"]}, 409
        return {"chat_id": run["chat_id"]}, 200

    # Execution

    def _run(self, row):
        """Start one run; its outcome is the job's, failures to start are recorded here."""
        db = self.get_db()
        running = db.execute(
            "SELECT 1 FROM scheduled_runs r JOIN chat_jobs j ON j.id = r.job_id "
            "WHERE r.task_id = ? AND j.status = 'running'", (row["id"],),
        ).fetchone()
        chat_id = job_id = error = None
        status = "started"
        if running:
            status, error = "skipped", localized_message("schedule.stillRunning")
        else:
            try:
                chat_id, job_id, error = self._start(row)
            except Exception as exc:
                self.logger.exception("Attività programmata %s non avviata", row["id"])
                error = str(exc) or type(exc).__name__
            if error:
                status = "failed"
        db.execute(
            "INSERT INTO scheduled_runs (task_id, chat_id, job_id, started_at, status, error) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (row["id"], chat_id, job_id, self.clock(), status,
             json.dumps(error) if error else None),
        )
        db.execute(
            "DELETE FROM scheduled_runs WHERE task_id = ? AND rowid NOT IN ("
            "SELECT rowid FROM scheduled_runs WHERE task_id = ? "
            "ORDER BY started_at DESC, rowid DESC LIMIT ?)",
            (row["id"], row["id"], RUNS_KEPT),
        )
        db.commit()
        return {"chat_id": chat_id, "error": error}

    def _start(self, row):
        payload, status = self.create_chat({
            "provider": row["provider"],
            **({"cwd": row["directory"]} if row["directory"] else {}),
        })
        if status != 200:
            return None, None, payload["error"]
        chat_id, job_id = payload["chat_id"], str(uuid.uuid4())
        payload, status = self.submit({
            "message": row["prompt"], "chat_id": chat_id, "mode": row["mode"],
            "model": row["model"], "async": "true", "request_id": job_id,
        })
        if status not in (200, 202):
            return chat_id, None, payload.get("error") or f"HTTP {status}"
        db = self.get_db()
        started = datetime.fromtimestamp(self.clock()).strftime("%d/%m %H:%M")
        db.execute(
            "UPDATE chats SET pending_title = ? WHERE id = ?",
            (f"{row['name']} · {started}", chat_id),
        )
        db.commit()
        return chat_id, job_id, None

    def tick(self):
        """Run what is due. A missed time runs once, unless it is too old."""
        with self.database_scope():
            db = self.get_db()
            now = self.clock()
            for row in db.execute(
                "SELECT * FROM scheduled_tasks WHERE enabled = 1 AND next_run_at <= ?", (now,),
            ).fetchall():
                claimed = db.execute(
                    "UPDATE scheduled_tasks SET next_run_at = ? WHERE id = ? AND next_run_at = ?",
                    (next_run(json.loads(row["schedule"]), now), row["id"], row["next_run_at"]),
                )
                db.commit()
                if claimed.rowcount and now - row["next_run_at"] <= CATCH_UP_SECONDS:
                    self._run(row)

    async def run_forever(self):
        while True:
            await asyncio.sleep(TICK_SECONDS)
            try:
                await asyncio.to_thread(self.tick)
            except (OSError, RuntimeError, sqlite3.Error, ValueError):
                self.logger.exception("Controllo delle attività programmate non riuscito")

    def start(self):
        self.task = asyncio.create_task(self.run_forever())

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
