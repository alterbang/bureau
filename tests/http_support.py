import json
import socket
import ssl
from dataclasses import dataclass
from email.message import Message
from http.cookies import SimpleCookie
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import (
    HTTPSHandler, HTTPRedirectHandler, Request, build_opener,
)

import uvicorn

from bureau.services.tls import ensure_tls_certificates
from fake_sdk import FakeSdk


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        return None


@dataclass
class HttpResponse:
    status: int
    headers: Message
    body: bytes


class _Server(uvicorn.Server):
    def __init__(self, config, ready):
        super().__init__(config)
        self.ready = ready

    async def startup(self, sockets=None):
        await super().startup(sockets)
        self.ready.set()


class HttpTestServer:
    def __init__(self, app, tls_dir=None):
        self.app = app
        self._client_ssl_context = None
        tls = {}
        scheme = "http"
        if tls_dir is not None:
            ca_cert, server_cert, server_key = ensure_tls_certificates(
                tls_dir, ["DNS:localhost"],
            )
            tls = {"ssl_certfile": str(server_cert), "ssl_keyfile": str(server_key)}
            self._client_ssl_context = ssl.create_default_context(
                cafile=str(ca_cert),
            )
            scheme = "https"
        self._socket = socket.socket()
        self._socket.bind(("127.0.0.1", 0))
        self.port = self._socket.getsockname()[1]
        self.ready = Event()
        self._server = _Server(
            uvicorn.Config(
                app, loop="asyncio", http="h11", ws="none", access_log=False,
                proxy_headers=False, lifespan="on", log_config=None, **tls,
            ),
            self.ready,
        )
        self._thread = Thread(target=self._serve, daemon=True)
        host = "localhost" if tls_dir is not None else "127.0.0.1"
        self._url = f"{scheme}://{host}:{self.port}"
        self._cookie = ""
        self.session_cookie_header = ""
        self._cleanups = []

    @property
    def backend(self):
        return self.app.state.runtime

    def _serve(self):
        try:
            self._server.run(sockets=[self._socket])
        finally:
            self.ready.set()

    def start(self, password):
        self._thread.start()
        if not self.ready.wait(10) or not self._server.started:
            self.close()
            raise RuntimeError("Server HTTP di prova non avviato")
        response = self.request(
            "/api/login",
            method="POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps({"password": password}).encode("utf-8"),
            authenticated=False,
        )
        if response.status != 200:
            self.close()
            raise RuntimeError(f"accesso test HTTP non riuscito: {response.status}")
        cookies = SimpleCookie()
        self.session_cookie_header = response.headers.get("Set-Cookie", "")
        cookies.load(self.session_cookie_header)
        session_cookie = cookies.get("session")
        if session_cookie is None:
            self.close()
            raise RuntimeError("cookie di sessione test non ricevuto")
        self._cookie = f"session={session_cookie.value}"
        return self

    def request(
        self, path, *, method="GET", headers=None, body=None, authenticated=True,
    ):
        request_headers = dict(headers or {})
        if authenticated and self._cookie:
            request_headers["Cookie"] = self._cookie
        request = Request(
            self._url + path,
            data=body,
            headers=request_headers,
            method=method,
        )
        handlers = [_NoRedirect]
        if self._client_ssl_context is not None:
            handlers.append(HTTPSHandler(context=self._client_ssl_context))
        opener = build_opener(*handlers)
        try:
            with opener.open(request, timeout=10) as response:
                return HttpResponse(
                    response.status, response.headers, response.read(),
                )
        except HTTPError as response:
            with response:
                return HttpResponse(
                    response.code, response.headers, response.read(),
                )

    def open_stream(self, path, *, headers=None, authenticated=True):
        request_headers = dict(headers or {})
        if authenticated and self._cookie:
            request_headers["Cookie"] = self._cookie
        request = Request(self._url + path, headers=request_headers)
        handlers = [_NoRedirect]
        if self._client_ssl_context is not None:
            handlers.append(HTTPSHandler(context=self._client_ssl_context))
        return build_opener(*handlers).open(request, timeout=10)

    def seed_web_fetch_svg(self, svg):
        import hashlib
        import uuid

        chat_id = str(uuid.uuid4())
        session_dir = self.backend.SESSION_STATE_DIR / chat_id
        session_dir.mkdir(parents=True)
        url = "https://example.invalid/image.svg"
        events = [
            {"type": "user.message", "data": {"content": "Mostra l'immagine"}},
            {"type": "tool.execution_start", "data": {
                "toolName": "web_fetch",
                "toolCallId": "fetch-1",
                "arguments": {"url": url, "raw": True, "start_index": 0},
            }},
            {"type": "tool.execution_complete", "data": {
                "toolCallId": "fetch-1",
                "success": True,
                "result": {"content": f"Contents of {url}:\n{svg}"},
            }},
        ]
        (session_dir / "events.jsonl").write_text(
            "".join(json.dumps(event) + "\n" for event in events),
            encoding="utf-8",
        )
        FakeSdk(self.backend).install(self)
        return chat_id, hashlib.sha256(svg.encode("utf-8")).hexdigest()

    def addCleanup(self, function, *args, **kwargs):
        self._cleanups.append((function, args, kwargs))

    def close(self):
        self._server.should_exit = True
        self._thread.join(timeout=5)
        self._socket.close()
        if self._thread.is_alive():
            raise RuntimeError("Server HTTP di prova non terminato")
        while self._cleanups:
            function, args, kwargs = self._cleanups.pop()
            function(*args, **kwargs)
