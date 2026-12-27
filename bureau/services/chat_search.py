"""Full-text search over the native histories shown in the chat list.

The index is a disposable copy: provider sessions remain the only history source.
"""

import re
import sqlite3
import threading
import time
import unicodedata
from contextlib import closing
from functools import lru_cache

from bureau.core.db import connect_db, initialize_journal
from bureau.core.service_result import localized_message

INDEX_VERSION = 1
INDEXED_ROLES = frozenset({"user", "bot", "plan"})
MIN_QUERY_LENGTH = 2
MAX_QUERY_LENGTH = 200
MAX_TERMS = 10
SYNC_INTERVAL = 10
PREVIEW_MATCHES = 3
EXPANDED_MATCHES = 200
DEFAULT_CHATS = 50
MAX_CHATS = 1000
SNIPPET_BEFORE = 70
SNIPPET_AFTER = 150


@lru_cache(maxsize=4096)
def fold_character(character):
    if character.isspace():
        return " "
    return "".join(
        item for item in unicodedata.normalize("NFKD", character)
        if not unicodedata.combining(item)
    ).casefold()


def fold(text):
    """Ignore case and accents; every whitespace character becomes a space."""
    if text.isascii():
        return re.sub(r"\s", " ", text).lower()
    return "".join(map(fold_character, text))


def parse_terms(query):
    terms = []
    for phrase, word in re.findall(r'"([^"]+)"|([^\s"]+)', query):
        term = fold(phrase or word).strip()
        if term and term not in terms:
            terms.append(term)
    return terms


def original_offsets(text, limit):
    """Map each folded character, up to limit, to its index in the original text."""
    if text.isascii():
        return range(min(len(text), limit))
    offsets = []
    for index, character in enumerate(text):
        offsets.extend([index] * len(fold_character(character)))
        if len(offsets) >= limit:
            break
    return offsets


def match_segments(text, folded, terms, *, window=True):
    """Split text into plain and matching parts, around the first match if windowed."""
    first = min((position for term in terms
                 if (position := folded.find(term)) >= 0), default=0)
    start = max(0, first - SNIPPET_BEFORE) if window else 0
    end = min(len(folded), first + SNIPPET_AFTER) if window else len(folded)
    ranges = []
    for term in terms:
        position = folded.find(term, start)
        while 0 <= position < end:
            ranges.append((position, position + len(term)))
            position = folded.find(term, position + len(term))
    merged = []
    for low, high in sorted(ranges):
        if merged and low <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], high)
        else:
            merged.append([low, high])
    if merged:
        end = max(end, merged[-1][1])
    offsets = original_offsets(text, end + 1)

    def original(position):
        return offsets[position] if position < len(offsets) else len(text)

    segments = []

    def add(low, high, match):
        part = text[original(low):original(high)]
        if window:
            part = re.sub(r"\s", " ", part)
        if part:
            segments.append({"text": part, "match": match})

    if start > 0:
        segments.append({"text": "…", "match": False})
    cursor = start
    for low, high in merged:
        add(cursor, low, False)
        add(low, high, True)
        cursor = high
    add(cursor, end, False)
    if end < len(folded):
        segments.append({"text": "…", "match": False})
    return segments


class ChatSearchService:
    def __init__(self, *, path, database_scope, list_chats, read_messages, logger,
                 clock=time.monotonic):
        self.path = path
        self.database_scope = database_scope
        self.list_chats = list_chats
        self.read_messages = read_messages
        self.logger = logger
        self.clock = clock
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._ready = False
        self._thread = None
        self._last_sync = None
        self._state = {"running": False, "done": 0, "total": 0, "list_failed": False}
        # Unreadable chats are retried only after they change or Bureau restarts.
        self._failures = {}

    def _create_index(self):
        self.path.touch(mode=0o600, exist_ok=True)
        initialize_journal(self.path)
        with closing(connect_db(self.path)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == INDEX_VERSION:
                return
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("DROP TABLE IF EXISTS messages")
                db.execute("DROP TABLE IF EXISTS chats")
                db.execute(
                    "CREATE TABLE chats (id TEXT PRIMARY KEY, title TEXT NOT NULL, "
                    "title_folded TEXT NOT NULL, provider TEXT NOT NULL, cwd TEXT, "
                    "last_message_at TEXT NOT NULL, indexed_at TEXT)"
                )
                db.execute(
                    "CREATE TABLE messages (chat_id TEXT NOT NULL, position INTEGER NOT NULL, "
                    "ts TEXT, content TEXT NOT NULL, folded TEXT NOT NULL, "
                    "PRIMARY KEY (chat_id, position))"
                )
                db.execute(f"PRAGMA user_version = {INDEX_VERSION}")

    def _connect(self):
        with self._lock:
            if not self._ready:
                try:
                    self._create_index()
                except sqlite3.OperationalError:
                    raise
                except sqlite3.DatabaseError:
                    self.logger.exception("Indice di ricerca non valido: viene ricreato")
                    for suffix in ("", "-wal", "-shm"):
                        self.path.with_name(self.path.name + suffix).unlink(missing_ok=True)
                    self._create_index()
                self._ready = True
        return closing(connect_db(self.path))

    def start_sync(self):
        with self._lock:
            if self._stop.is_set() or self._state["running"] or (
                self._last_sync is not None
                and self.clock() - self._last_sync < SYNC_INTERVAL
            ):
                return
            self._state = {"running": True, "done": 0, "total": 0, "list_failed": False}
            self._thread = threading.Thread(
                target=self._run_sync, name="bureau-chat-search", daemon=True,
            )
            self._thread.start()

    def _run_sync(self):
        try:
            self.sync()
        except Exception:
            self.logger.exception("Aggiornamento dell'indice di ricerca non riuscito")
            self._update_state(list_failed=True)
        finally:
            with self._lock:
                self._last_sync = self.clock()
                self._state["running"] = False

    def _update_state(self, **values):
        with self._lock:
            self._state.update(values)

    def sync(self):
        """Refresh the index from the chat list, reading only the changed sessions."""
        with self.database_scope():
            chats, status = self.list_chats()
        if status != 200:
            self._update_state(list_failed=True)
            return
        listed = {chat["id"]: chat for chat in chats}
        with self._connect() as db, db:
            indexed = {
                row["id"]: row["indexed_at"]
                for row in db.execute("SELECT id, indexed_at FROM chats")
            }
            for chat_id in indexed.keys() - listed.keys():
                self._delete(db, chat_id)
            db.executemany(
                "INSERT INTO chats (id, title, title_folded, provider, cwd, last_message_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
                "title = excluded.title, title_folded = excluded.title_folded, "
                "provider = excluded.provider, cwd = excluded.cwd, "
                "last_message_at = excluded.last_message_at",
                [(chat["id"], chat["title"] or "", fold(chat["title"] or ""),
                  chat["provider"], chat.get("cwd"), chat["last_message_at"] or "")
                 for chat in chats],
            )
        self._failures = {
            chat_id: version for chat_id, version in self._failures.items()
            if chat_id in listed and version == listed[chat_id]["last_message_at"]
        }
        pending = [
            chat for chat in chats
            if indexed.get(chat["id"]) != (chat["last_message_at"] or "")
            and chat["id"] not in self._failures
            # A running chat changes continuously: refresh it once it settles.
            and not (chat.get("running") and indexed.get(chat["id"]) is not None)
        ]
        self._update_state(total=len(pending))
        for done, chat in enumerate(pending, 1):
            if self._stop.is_set():
                return
            self._index_chat(chat)
            self._update_state(done=done)

    def _index_chat(self, chat):
        chat_id = chat["id"]
        try:
            with self.database_scope():
                messages, status = self.read_messages(chat_id)
        except Exception:
            self.logger.exception("Impossibile indicizzare la chat %s", chat_id)
            status = 500
        if status != 200:
            if not self._stop.is_set():
                self._failures[chat_id] = chat["last_message_at"]
            return
        rows = [
            (chat_id, position, message.get("ts"), message["content"], fold(message["content"]))
            for position, message in enumerate(messages)
            if message.get("role") in INDEXED_ROLES
            and isinstance(message.get("content"), str)
        ]
        with self._connect() as db, db:
            # The update also takes the write lock; a chat deleted meanwhile stays deleted.
            updated = db.execute(
                "UPDATE chats SET indexed_at = ? WHERE id = ?",
                (chat["last_message_at"] or "", chat_id),
            ).rowcount
            db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
            if updated:
                db.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?)", rows)

    @staticmethod
    def _delete(db, chat_id):
        db.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
        db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))

    def remove(self, chat_id):
        if not self.path.exists():
            return
        try:
            with self._connect() as db, db:
                self._delete(db, chat_id)
        except sqlite3.Error:
            # The chat is already gone: the next synchronization drops it.
            self.logger.exception("Impossibile rimuovere la chat %s dall'indice", chat_id)

    def search(self, data):
        query = data.get("query") if isinstance(data, dict) else None
        terms = parse_terms(query) if isinstance(query, str) else []
        if (not terms or len(query) > MAX_QUERY_LENGTH or len(terms) > MAX_TERMS
                or max(map(len, terms)) < MIN_QUERY_LENGTH):
            return {"error": localized_message("chat.search.invalidQuery")}, 400
        limit = data.get("limit", DEFAULT_CHATS)
        expand = data.get("expand", [])
        if (type(limit) is not int or not 1 <= limit <= MAX_CHATS
                or not isinstance(expand, list) or len(expand) > MAX_CHATS
                or not all(isinstance(item, str) for item in expand)):
            return {"error": localized_message("chat.search.invalidQuery")}, 400
        self.start_sync()
        # State first: rows written after the read are picked up by the next poll.
        with self._lock:
            indexing = {**self._state, "failed": len(self._failures)}
        condition = " AND ".join(["instr({0}, ?) > 0"] * len(terms))
        with self._connect() as db:
            counts = {
                row["chat_id"]: row["matches"]
                for row in db.execute(
                    "SELECT chat_id, COUNT(*) AS matches FROM messages WHERE "
                    + condition.format("folded") + " GROUP BY chat_id", terms,
                )
            }
            titled = {
                row["id"] for row in db.execute(
                    "SELECT id FROM chats WHERE " + condition.format("title_folded"), terms,
                )
            }
            found = [
                row for row in db.execute(
                    "SELECT id, title, title_folded, provider, cwd, last_message_at "
                    "FROM chats ORDER BY last_message_at DESC, id",
                ) if row["id"] in counts or row["id"] in titled
            ]
            chats = []
            for row in found[:limit]:
                matches = db.execute(
                    "SELECT position, ts, content, folded FROM messages WHERE chat_id = ? AND "
                    + condition.format("folded") + " ORDER BY position DESC LIMIT ?",
                    (row["id"], *terms,
                     EXPANDED_MATCHES if row["id"] in expand else PREVIEW_MATCHES),
                ).fetchall() if row["id"] in counts else []
                chats.append({
                    "id": row["id"],
                    "title": match_segments(
                        row["title"], row["title_folded"],
                        terms if row["id"] in titled else [], window=False,
                    ),
                    "provider": row["provider"], "cwd": row["cwd"],
                    "last_message_at": row["last_message_at"],
                    "match_count": counts.get(row["id"], 0),
                    "matches": [
                        {"position": match["position"], "ts": match["ts"],
                         "snippet": match_segments(match["content"], match["folded"], terms)}
                        for match in matches
                    ],
                })
        return {
            "terms": terms, "chats": chats, "chat_count": len(found),
            "match_count": sum(counts.values()), "indexing": indexing,
        }, 200

    def close(self):
        self._stop.set()

    def join(self, timeout=5):
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                self.logger.warning("Indicizzazione delle chat ancora in corso alla chiusura")
