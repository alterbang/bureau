import isolated_env
import tempfile
import unittest
import uuid
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from bureau.services.scheduled_tasks import next_run


def at(*parts):
    return datetime(*parts).timestamp()


class NextRunTests(unittest.TestCase):
    def test_each_frequency(self):
        # Venerdì 1 gennaio 2027, ore 10:30.
        now = at(2027, 1, 1, 10, 30)
        for schedule, expected in (
            ({"kind": "hourly", "time": "00:45"}, at(2027, 1, 1, 10, 45)),
            ({"kind": "hourly", "time": "00:30"}, at(2027, 1, 1, 11, 30)),
            ({"kind": "daily", "time": "11:00"}, at(2027, 1, 1, 11, 0)),
            ({"kind": "daily", "time": "10:30"}, at(2027, 1, 2, 10, 30)),
            ({"kind": "weekdays", "time": "09:00"}, at(2027, 1, 4, 9, 0)),
            ({"kind": "weekly", "time": "09:00", "weekday": 4}, at(2027, 1, 8, 9, 0)),
            ({"kind": "weekly", "time": "09:00", "weekday": 6}, at(2027, 1, 3, 9, 0)),
        ):
            with self.subTest(schedule=schedule):
                self.assertEqual(next_run(schedule, now), expected)


class ScheduledTaskTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(home.cleanup)
        self.directory = str(Path(home.name).resolve())
        self.backend = isolated_env.create_test_backend(self, home=home.name)
        self.client = isolated_env.test_client(self.backend, base_url="https://localhost")
        self.client.post("/api/login", json={"password": isolated_env.TEST_PASSWORD})
        self.service = self.backend.SCHEDULED_TASKS
        self.now = at(2027, 1, 1, 8, 0)
        self.submitted = []
        for name, value in (
            ("clock", lambda: self.now), ("create_chat", self.create_chat), ("submit", self.submit),
        ):
            patcher = patch.object(self.service, name, new=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def create_chat(self, data):
        chat_id = str(uuid.uuid4())
        db = self.backend.get_db()
        db.execute(
            "INSERT INTO chats (id, title, created_at, provider, working_directory) "
            "VALUES (?, 'Chat', '2027-01-01', ?, ?)", (chat_id, data["provider"], data.get("cwd")),
        )
        db.commit()
        return {"chat_id": chat_id}, 200

    def submit(self, data):
        self.submitted.append(data)
        db = self.backend.get_db()
        db.execute(
            "INSERT INTO chat_jobs (id, chat_id, status, owner_pid) VALUES (?, ?, 'running', 0)",
            (data["request_id"], data["chat_id"]),
        )
        db.commit()
        return {}, 202

    def finish_jobs(self):
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("UPDATE chat_jobs SET status = 'done'")
            db.commit()

    def payload(self, **changes):
        return {
            "name": "Rapporto", "prompt": "Riassumi", "provider": "claude", "model": "auto",
            "mode": "auto", "directory": self.directory,
            "schedule": {"kind": "daily", "time": "09:00"}, **changes,
        }

    def call(self, method, path="", body=None):
        return self.client.request(
            method, f"/api/scheduled-tasks{path}", json=body, headers={"X-Bureau-Request": "1"},
        )

    def tasks(self):
        return self.call("GET").json()["tasks"]

    def test_invalid_tasks_are_refused(self):
        for changes in (
            {"name": " "}, {"prompt": ""}, {"provider": "nessuno"}, {"mode": "autopilot"},
            {"model": "a b"}, {"directory": "relativa"}, {"directory": self.directory + "/assente"},
            {"schedule": {"kind": "daily", "time": "25:00"}}, {"schedule": {"kind": "mai"}},
            {"schedule": {"kind": "weekly", "time": "09:00", "weekday": True}},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.call("POST", body=self.payload(**changes)).status_code, 400)
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.client.request("GET", "/api/scheduled-tasks").status_code, 200)

    def test_due_task_runs_once_and_overlap_is_skipped(self):
        self.assertEqual(self.call("POST", body=self.payload()).status_code, 200)
        self.service.tick()
        self.assertEqual(self.submitted, [])
        self.now = at(2027, 1, 1, 9, 0, 5)
        self.service.tick()
        self.service.tick()
        [sent] = self.submitted
        self.assertEqual((sent["message"], sent["mode"], sent["async"]), ("Riassumi", "auto", "true"))
        [task] = self.tasks()
        self.assertEqual(task["next_run_at"], at(2027, 1, 2, 9, 0))
        self.assertEqual(task["runs"][0]["status"], "running")
        self.assertEqual(task["runs"][0]["chat_id"], sent["chat_id"])
        with self.backend.DATABASE_SCOPE.open():
            self.assertEqual(self.backend.get_db().execute(
                "SELECT pending_title FROM chats WHERE id = ?", (sent["chat_id"],),
            ).fetchone()[0], "Rapporto · 01/01 09:00")
        self.now = at(2027, 1, 2, 9, 0, 5)
        self.service.tick()
        self.assertEqual(len(self.submitted), 1)
        self.finish_jobs()
        runs = self.tasks()[0]["runs"]
        self.assertEqual([run["status"] for run in runs], ["skipped", "done"])
        self.assertIsInstance(runs[0]["error"], str)

    def test_missed_runs_are_caught_up_once_within_a_week(self):
        self.call("POST", body=self.payload())
        self.now = at(2027, 1, 4, 15, 0)
        self.service.tick()
        self.assertEqual(len(self.submitted), 1)
        self.finish_jobs()
        self.now = at(2027, 1, 20, 15, 0)
        self.service.tick()
        self.assertEqual(len(self.submitted), 1)
        self.assertEqual(self.tasks()[0]["next_run_at"], at(2027, 1, 21, 9, 0))

    def test_pause_edit_run_now_and_delete(self):
        task_id = self.call("POST", body=self.payload()).json()["id"]
        self.assertEqual(
            self.call("PUT", f"/{task_id}/enabled", {"enabled": False}).status_code, 200)
        self.now = at(2027, 1, 1, 9, 1)
        self.service.tick()
        self.assertEqual(self.submitted, [])
        edited = self.payload(name="Nuovo", schedule={"kind": "hourly", "time": "00:15"})
        self.assertEqual(self.call("PUT", f"/{task_id}", edited).status_code, 200)
        [task] = self.tasks()
        self.assertEqual((task["name"], task["enabled"], task["next_run_at"]), ("Nuovo", False, None))
        chat_id = self.call("POST", f"/{task_id}/run", {}).json()["chat_id"]
        self.assertEqual(self.submitted[0]["chat_id"], chat_id)
        self.assertEqual(self.call("POST", f"/{task_id}/run", {}).status_code, 409)
        self.call("PUT", f"/{task_id}/enabled", {"enabled": True})
        self.assertEqual(self.tasks()[0]["next_run_at"], at(2027, 1, 1, 9, 15))
        self.assertEqual(self.call("DELETE", f"/{task_id}").status_code, 200)
        self.assertEqual(self.tasks(), [])
        for method, path in (("DELETE", ""), ("PUT", ""), ("POST", "/run")):
            self.assertEqual(
                self.call(method, f"/{task_id}{path}", self.payload()).status_code, 404)

    def test_failure_to_start_is_recorded_and_later_tasks_still_run(self):
        self.call("POST", body=self.payload(name="Primo"))
        self.call("POST", body=self.payload(name="Secondo"))
        working = self.service.submit
        results = iter([lambda data: (_ for _ in ()).throw(RuntimeError("guasto")), working])
        self.service.submit = lambda data: next(results)(data)
        self.now = at(2027, 1, 1, 9, 0, 1)
        self.service.tick()
        first, second = self.tasks()
        self.assertEqual((first["runs"][0]["status"], first["runs"][0]["error"]), ("failed", "guasto"))
        self.assertEqual(second["runs"][0]["status"], "running")


if __name__ == "__main__":
    unittest.main()
