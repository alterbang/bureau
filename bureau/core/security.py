"""Controlli condivisi per le richieste API e il login."""

import math
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlparse


_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_TRANSFER_ENDPOINTS = {"/api/chat-transfers", "/api/chat-transfers/test"}


def mutation_request_error(method, path, headers, host):
    if not path.startswith("/api/") or method.upper() not in _MUTATING_METHODS:
        return None
    if path == "/api/login" or (
        method.upper() == "POST" and path in _TRANSFER_ENDPOINTS
    ):
        return None

    origin = headers.get("Origin")
    if origin:
        try:
            parsed = urlparse(origin)
        except ValueError:
            return "origin non valido"
        origin_matches = (
            parsed.scheme in {"http", "https"}
            and not parsed.username
            and not parsed.password
            and not parsed.path
            and not parsed.params
            and not parsed.query
            and not parsed.fragment
            and parsed.netloc.casefold() == host.casefold()
        )
    else:
        origin_matches = True

    if (
        headers.get("X-Bureau-Request") != "1"
        or headers.get("Sec-Fetch-Site") == "cross-site"
        or not origin_matches
    ):
        return "richiesta cross-site o intestazione di protezione mancante"
    return None


class LoginAttemptLimiter:
    def __init__(self, *, max_attempts=5, window_seconds=300, clock=time.monotonic):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._clock = clock
        self._attempts = defaultdict(deque)
        self._lock = threading.Lock()

    def retry_after(self, client_ip):
        now = self._clock()
        with self._lock:
            attempts = self._attempts[client_ip]
            self._discard_expired(attempts, now)
            if len(attempts) < self.max_attempts:
                return None
            return max(1, math.ceil(attempts[0] + self.window_seconds - now))

    def record_failure(self, client_ip):
        now = self._clock()
        with self._lock:
            attempts = self._attempts[client_ip]
            self._discard_expired(attempts, now)
            attempts.append(now)
            return None

    def record_success(self, client_ip):
        with self._lock:
            self._attempts.pop(client_ip, None)

    def _discard_expired(self, attempts, now):
        while attempts and now - attempts[0] >= self.window_seconds:
            attempts.popleft()
