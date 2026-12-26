import isolated_env
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing, nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from bureau.services.chat_search import ChatSearchService, fold, parse_terms


def chat(chat_id, title="Titolo", date="2026-01-01T00:00:00Z", **values):
    return {"id": chat_id, "title": title, "provider": "copilot", "cwd": "/progetto",
            "last_message_at": date, "running": False, **values}


def text(segments):
    return "".join(segment["text"] for segment in segments)


def marked(segments):
    return [segment["text"] for segment in segments if segment["match"]]


class ChatSearchTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "searchindex.db"
        self.chats = []
        self.messages = {}
        self.reads = []
        self.service = self.create_service()

    def create_service(self):
        def read(chat_id):
            self.reads.append(chat_id)
            messages = self.messages[chat_id]
            if isinstance(messages, Exception):
                raise messages
            return messages, 200

        return ChatSearchService(
            path=self.path, database_scope=nullcontext,
            list_chats=lambda: (self.chats, 200), read_messages=read, logger=Mock(),
        )

    def search(self, query, **options):
        with patch.object(self.service, "start_sync"):
            payload, status = self.service.search({"query": query, **options})
        self.assertEqual(status, 200, payload)
        return payload

    def test_folding_and_terms(self):
        self.assertEqual(fold("Perché\nÈ"), "perche e")
        self.assertEqual(fold("cafe\u0301"), "cafe")
        self.assertEqual(parse_terms('Città "due  parole" città'), ["citta", "due  parole"])

    def test_matches_roles_accents_and_history_positions(self):
        self.chats = [chat("a", "Così"), chat("b", date="2026-02-01T00:00:00Z")]
        self.messages = {
            "a": [
                {"role": "user", "content": "Dimmi perché", "ts": "t0"},
                {"role": "thought", "content": "perche nascosto"},
                {"role": "tool", "data": {}},
                {"role": "bot", "content": "Risposta: PERCHE sì, è così", "ts": "t3"},
            ],
            "b": [{"role": "user", "content": "altro 100% perché_no"}],
        }
        self.service.sync()
        result = self.search("perche")
        self.assertEqual([item["id"] for item in result["chats"]], ["b", "a"])
        self.assertEqual(result["match_count"], 3)
        matches = result["chats"][1]["matches"]
        self.assertEqual([item["position"] for item in matches], [3, 0])
        self.assertEqual(marked(matches[1]["snippet"]), ["perché"])
        self.assertEqual(text(matches[0]["snippet"]), "Risposta: PERCHE sì, è così")
        # Every word must be in the same message; wildcards are literal.
        self.assertEqual(self.search("dimmi risposta")["chat_count"], 0)
        self.assertEqual(self.search("100%")["chat_count"], 1)
        titled = self.search("cosi")["chats"][0]
        self.assertEqual(marked(titled["title"]), ["Così"])

    def test_snippet_is_centered_and_marks_after_expanding_characters(self):
        self.chats = [chat("a")]
        self.messages = {"a": [{
            "role": "bot", "content": "ﬁ … " * 100 + "obiettivo è qui" + " z" * 400,
        }]}
        self.service.sync()
        snippet = self.search("obiettivo")["chats"][0]["matches"][0]["snippet"]
        self.assertEqual(marked(snippet), ["obiettivo"])
        self.assertLess(len(text(snippet)), 260)
        self.assertEqual((snippet[0]["text"], snippet[-1]["text"]), ("…", "…"))

    def test_only_changed_chats_are_read_and_missing_ones_removed(self):
        self.chats = [chat("a"), chat("b")]
        self.messages = {
            "a": [{"role": "user", "content": "prima"}],
            "b": [{"role": "user", "content": "prima"}],
        }
        self.service.sync()
        self.service.sync()
        self.assertEqual(self.reads, ["a", "b"])
        self.messages["a"] = [{"role": "user", "content": "seconda"}]
        self.chats = [chat("a", "Nuovo", "2026-03-01T00:00:00Z", running=True)]
        self.service.sync()
        self.assertEqual(self.reads, ["a", "b"])
        self.assertEqual(self.search("prima")["chat_count"], 1)
        self.assertEqual(self.search("nuovo")["chat_count"], 1)
        self.chats[0]["running"] = False
        self.service.sync()
        self.assertEqual(self.search("prima")["chat_count"], 0)
        self.assertEqual(self.search("seconda")["chat_count"], 1)
        self.service.remove("a")
        self.assertEqual(self.search("seconda")["chat_count"], 0)

    def test_unreadable_chat_is_reported_and_does_not_stop_others(self):
        self.chats = [chat("a"), chat("b")]
        self.messages = {"a": RuntimeError("no"), "b": [{"role": "user", "content": "valida"}]}
        self.service.sync()
        self.service.sync()
        self.assertEqual(self.reads, ["a", "b"])
        result = self.search("valida")
        self.assertEqual((result["chat_count"], result["indexing"]["failed"]), (1, 1))

    def test_failed_list_keeps_the_previous_index(self):
        self.chats = [chat("a")]
        self.messages = {"a": [{"role": "user", "content": "valida"}]}
        self.service.sync()
        self.service.list_chats = lambda: ({"error": "no"}, 503)
        self.service.sync()
        result = self.search("valida")
        self.assertTrue(result["indexing"]["list_failed"])
        self.assertEqual(result["chat_count"], 1)

    def test_chat_deleted_while_being_read_is_not_restored(self):
        self.chats = [chat("a")]

        def read(chat_id):
            self.service.remove(chat_id)
            return [{"role": "user", "content": "eliminata"}], 200

        self.service.read_messages = read
        self.service.sync()
        self.assertEqual(self.search("eliminata")["chat_count"], 0)

    def test_preview_expansion_and_chat_limit(self):
        self.chats = [chat("a"), chat("b")]
        self.messages = {
            key: [{"role": "user", "content": "voce"}] * 5 for key in ("a", "b")
        }
        self.service.sync()
        result = self.search("voce", expand=["a"], limit=1)
        self.assertEqual((result["chat_count"], len(result["chats"])), (2, 1))
        self.assertEqual(len(result["chats"][0]["matches"]), 5)
        self.assertEqual(len(self.search("voce")["chats"][0]["matches"]), 3)

    def test_invalid_index_is_recreated(self):
        self.path.write_bytes(b"non un database" * 100)
        self.assertEqual(self.search("voce")["chat_count"], 0)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)

    def test_invalid_requests(self):
        for data in (None, [], {}, {"query": 1}, {"query": "a"}, {"query": '""'},
                     {"query": "a" * 201}, {"query": "ab", "limit": True},
                     {"query": "ab", "expand": "a"}):
            with self.subTest(data=data):
                self.assertEqual(self.service.search(data)[1], 400)

    def test_background_sync_runs_once_per_interval_and_stops(self):
        entered, release = threading.Event(), threading.Event()
        self.chats = [chat("a"), chat("b")]

        def read(chat_id):
            self.reads.append(chat_id)
            entered.set()
            release.wait(5)
            return [], 200

        self.service.read_messages = read
        self.service.start_sync()
        self.assertTrue(entered.wait(5))
        self.service.start_sync()
        self.service.close()
        release.set()
        self.service.join()
        self.assertEqual(self.reads, ["a"])
        self.service.start_sync()
        self.assertFalse(self.service._state["running"])


class ChatSearchRouteTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.backend = isolated_env.create_test_backend(self, home=temporary.name)
        self.client = isolated_env.test_client(self.backend)

    def test_indexing_waits_for_the_sidebar_list(self):
        listed = threading.Event()
        service = self.backend.COMPONENTS["bureau.chat_search"]
        module = self.backend.PROVIDER_REGISTRY.module("studio")

        def list_chats(*_args):
            listed.set()
            return []

        with patch.object(self.backend.PROVIDER_REGISTRY, "module", side_effect=(
            lambda provider_id: module if provider_id == "studio" else None
        )), patch.object(module.instance, "available", return_value=True), \
                patch.object(module.instance, "list_chats", side_effect=list_chats):
            with self.backend.chat_listing_service().lock:
                service.start_sync()
                self.assertFalse(listed.wait(0.2))
            self.assertTrue(listed.wait(5))
            service.join()

    def test_route_requires_login_and_searches_native_history(self):
        self.assertEqual(
            self.client.post("/api/chats/search", json={"query": "ab"}).status_code, 401)
        isolated_env.login(self.client)
        invalid = self.client.post("/api/chats/search", json={"query": "a"})
        self.assertEqual(invalid.status_code, 400)
        self.assertIsInstance(invalid.json()["error"], str)
        service = self.backend.COMPONENTS["bureau.chat_search"]
        module = self.backend.PROVIDER_REGISTRY.module("studio")
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("INSERT INTO chats (id, title, created_at, provider) "
                       "VALUES ('s1', '/badge', '2026-01-01T00:00:00Z', 'studio')")
            db.execute("INSERT INTO studio_messages (chat_id, role, content, ts) "
                       "VALUES ('s1', 'user', 'Testo unico', '2026-01-01T00:00:00Z')")
            db.commit()

        def studio_only(provider_id):
            return module if provider_id == "studio" else None

        with patch.object(self.backend.PROVIDER_REGISTRY, "module", side_effect=studio_only), \
                patch.object(module.instance, "available", return_value=True):
            self.client.post("/api/chats/search", json={"query": "unico"})
            service.join()
        response = self.client.post("/api/chats/search", json={"query": "unico"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        result = response.json()
        self.assertEqual([item["id"] for item in result["chats"]], ["s1"], result)
        self.assertEqual(result["chats"][0]["matches"][0]["position"], 0)
        self.assertTrue((self.backend.CONFIG.config_dir / "searchindex.db").is_file())


if __name__ == "__main__":
    unittest.main()
