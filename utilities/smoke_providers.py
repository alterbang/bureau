#!/usr/bin/env python3
"""Verify active providers via the Bureau instance HTTP APIs."""

import argparse
import getpass
import http.client
import http.cookiejar
import json
import os
from pathlib import Path
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


class SmokeTestError(RuntimeError):
    pass


class BureauClient:
    def __init__(self, base_url, ca_file):
        self.base_url = base_url.rstrip("/")
        self.origin = self.base_url
        cookies = http.cookiejar.CookieJar()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=str(ca_file))
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(cookies),
            urllib.request.HTTPSHandler(context=context),
        )

    def request(self, path, *, method="GET", json_body=None, form=None, timeout=30):
        headers = {"Accept": "application/json", "Origin": self.origin}
        body = None
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif form is not None:
            body = urllib.parse.urlencode(form).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        if method in {"POST", "PUT", "DELETE"}:
            headers["X-Bureau-Request"] = "1"
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=body, headers=headers, method=method,
        )
        try:
            try:
                response = self.opener.open(request, timeout=timeout)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                final_url = urllib.parse.urlsplit(response.geturl())
                expected_url = urllib.parse.urlsplit(self.base_url)
                if (final_url.scheme, final_url.netloc) != (
                    expected_url.scheme, expected_url.netloc,
                ):
                    raise SmokeTestError(f"{method} {path}: reindirizzamento verso un host diverso")
                raw = response.read()
                try:
                    payload = json.loads(raw.decode("utf-8")) if raw else {}
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise SmokeTestError(f"{method} {path}: risposta JSON non valida") from exc
                if not isinstance(payload, dict):
                    raise SmokeTestError(f"{method} {path}: risposta JSON inattesa")
                return response.status, payload
        except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            raise SmokeTestError(f"{method} {path}: {exc}") from exc

    def require_success(self, path, **kwargs):
        status, payload = self.request(path, **kwargs)
        if status >= 400:
            raise SmokeTestError(payload.get("error", f"HTTP {status}"))
        return payload

    def login(self, password):
        self.require_success("/api/login", method="POST", json_body={"password": password})

    def start_job(self, chat_id, provider, mode, permissions, prompt):
        job_id = str(uuid.uuid4())
        payload = self.require_success(
            "/api/chat/stream",
            method="POST",
            form={
                "message": prompt,
                "chat_id": chat_id,
                "model": "auto",
                "permissions": json.dumps(permissions),
                "mode": mode,
                "mcp_servers": "[]",
                "tool_permissions": "[]",
                "async": "true",
                "request_id": job_id,
            },
            timeout=30,
        )
        if payload.get("job_id") != job_id or payload.get("chat_id") != chat_id:
            raise SmokeTestError(f"{provider}: conferma di invio non valida")
        return job_id

    def job(self, job_id):
        return self.require_success(f"/api/chat/jobs/{job_id}")

    def wait_for_job(self, job_id, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = self.job(job_id)
            if state.get("status") != "running":
                return state
            if state.get("phase") == "waiting_for_user":
                raise SmokeTestError("job in attesa di una domanda interattiva")
            time.sleep(0.5)
        raise SmokeTestError(f"timeout in attesa del job {job_id}")

    def wait_for_abort_window(self, job_id, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = self.job(job_id)
            if state.get("status") != "running":
                raise SmokeTestError(
                    f"job terminato prima dell'abort ({state.get('status')})"
                )
            progress = state.get("progress") or {}
            if progress.get("content") or progress.get("tools") or progress.get("thoughts"):
                return state
            time.sleep(0.25)
        raise SmokeTestError("il job non ha prodotto progressi prima dell'abort")

    def abort(self, job_id):
        status, payload = self.request(
            f"/api/chat/jobs/{job_id}/abort", method="POST",
        )
        if status >= 400:
            raise SmokeTestError(payload.get("error", f"HTTP {status}"))
        return self.wait_for_job(job_id, timeout=120)


def certificate_path():
    if sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if not local_app_data:
            raise SmokeTestError("LOCALAPPDATA non impostata: impossibile trovare la CA Bureau")
        return Path(local_app_data) / "Bureau" / "bureau_tls" / "ca.crt"
    return Path.home() / ".bureau" / "bureau_tls" / "ca.crt"


def validate_base_url(value):
    parsed = urllib.parse.urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment):
        raise SmokeTestError("--url deve essere l'origine HTTPS di Bureau, senza percorso")
    try:
        parsed.port
    except ValueError as exc:
        raise SmokeTestError("--url contiene una porta non valida") from exc
    return f"https://{parsed.netloc}"


def record(checks, name, result):
    checks.append((name, result))


def run_provider(client, provider, enabled_modes):
    checks = []
    chat_id = None
    stage = "nuova chat"
    mode = "ask" if "ask" in enabled_modes else "agent"
    permissions = ["all"] if mode == "agent" else []
    capabilities = set(provider["capabilities"])
    provider_id = provider["id"]
    label = provider.get("label") or provider_id

    try:
        chat = client.require_success(
            "/api/new-chat", method="POST", json_body={"provider": provider_id},
        )
        chat_id = chat.get("chat_id")
        if not isinstance(chat_id, str) or not chat_id:
            raise SmokeTestError("il server non ha restituito l'ID chat")
        record(checks, "nuova chat", "OK")

        stage = "primo prompt"
        first_job = client.start_job(
            chat_id, provider_id, mode, permissions,
            "Rispondi brevemente con SMOKE_OK. Non usare strumenti e non modificare file.",
        )
        first_result = client.wait_for_job(first_job, timeout=180)
        if first_result.get("status") != "done":
            raise SmokeTestError(
                (first_result.get("result") or {}).get("error")
                or f"stato job: {first_result.get('status')}"
            )
        record(checks, "primo prompt", "OK")

        stage = "ripresa chat"
        second_job = client.start_job(
            chat_id, provider_id, mode, permissions,
            "Conferma la ripresa della stessa chat con la parola RIPRESA_OK. "
            "Non usare strumenti e non modificare file.",
        )
        second_result = client.wait_for_job(second_job, timeout=180)
        if second_result.get("status") != "done":
            raise SmokeTestError(
                (second_result.get("result") or {}).get("error")
                or f"stato job: {second_result.get('status')}"
            )
        record(checks, "ripresa chat", "OK")

        if "abort" in capabilities:
            stage = "abort"
            abort_job = client.start_job(
                chat_id, provider_id, mode, permissions,
                "Scrivi in italiano una risposta di almeno 4000 parole, senza usare "
                "strumenti e senza modificare file.",
            )
            client.wait_for_abort_window(abort_job)
            final_state = client.abort(abort_job)
            if (final_state.get("status") != "cancelled"
                    or final_state.get("abort_state") != "confirmed"):
                raise SmokeTestError(
                    "interruzione non confermata: "
                    f"{final_state.get('status')}/{final_state.get('abort_state')}"
                )
            record(checks, "abort", "OK")
        else:
            record(checks, "abort", "non previsto dalle capability")
    except SmokeTestError as exc:
        record(checks, stage, f"ERRORE: {exc}")
        remaining = ["primo prompt", "ripresa chat", "abort"]
        completed = {name for name, _ in checks}
        for name in remaining:
            if name not in completed:
                record(checks, name, "non eseguito dopo l'errore precedente")
    finally:
        if chat_id:
            try:
                client.require_success(
                    f"/api/chats/{chat_id}", method="DELETE",
                )
                record(checks, "eliminazione chat", "OK")
            except SmokeTestError as exc:
                record(
                    checks, "eliminazione chat",
                    f"ERRORE: {exc}; verificare la chat {chat_id} nell'istanza Bureau",
                )
        else:
            record(checks, "eliminazione chat", "non possibile: chat non creata")

    return label, checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="https://localhost:7891")
    parser.add_argument("--provider", help="esegue i controlli su un solo provider attivo")
    parser.add_argument("--yes", action="store_true", help="salta la conferma esplicita")
    args = parser.parse_args()

    print(
        "ATTENZIONE: lo smoke test invia prompt ai provider attivi, può consumare "
        "crediti reali e crea sessioni che verranno eliminate.",
        file=sys.stderr,
    )
    if not args.yes and input("Continuare? [s/N] ").strip().casefold() not in {
        "s", "si", "sì", "y", "yes",
    }:
        print("Smoke test annullato.", file=sys.stderr)
        return 1

    try:
        base_url = validate_base_url(args.url)
        ca_file = certificate_path()
        if not ca_file.is_file():
            raise SmokeTestError(f"CA Bureau non trovata: {ca_file}")
        client = BureauClient(base_url, ca_file)
        password = getpass.getpass("Password Bureau: ")
        client.login(password)
        catalog = client.require_success("/api/providers").get("providers")
        settings = client.require_success("/api/providers/settings").get("providers")
        if not isinstance(catalog, list) or not isinstance(settings, dict):
            raise SmokeTestError("risposta elenco provider non valida")

        providers = [
            provider for provider in catalog
            if isinstance(provider, dict) and settings.get(provider.get("id")) is True
        ]
        if args.provider:
            selected = next(
                (provider for provider in catalog
                 if isinstance(provider, dict) and provider.get("id") == args.provider),
                None,
            )
            if selected is None:
                raise SmokeTestError(f"provider sconosciuto: {args.provider}")
            if settings.get(args.provider) is not True:
                raise SmokeTestError(f"provider disattivato: {args.provider}")
            providers = [selected]
        if not providers:
            print("Nessun provider attivo da verificare.")
            return 0

        outcomes = []
        for provider in providers:
            modes = provider.get("modes")
            if (not isinstance(modes, list) or not modes
                    or not isinstance(provider.get("capabilities"), list)
                    or not isinstance(provider.get("id"), str)):
                outcomes.append((provider.get("label", provider.get("id", "?")), [
                    ("controlli", "ERRORE: capability o modalità non valide"),
                ]))
                continue
            if "ask" not in modes and modes != ["agent"]:
                outcomes.append((provider.get("label", provider["id"]), [
                    ("controlli", "ERRORE: modalità Ask o Agent non disponibile"),
                ]))
                continue
            outcomes.append(run_provider(client, provider, modes))

        failed = False
        print("\nRiepilogo smoke test:")
        for label, checks in outcomes:
            print(f"- {label}:")
            for name, result in checks:
                print(f"  {name}: {result}")
                failed |= result.startswith("ERRORE:")
        return 1 if failed else 0
    except SmokeTestError as exc:
        print(f"Errore smoke test: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
