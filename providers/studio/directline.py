"""Client HTTP per il protocollo Direct Line di Copilot Studio."""

import json
import re
import urllib.error
import urllib.request


from bureau.core.providers import DirectLineError, LocalizedDirectLineError
from bureau.core.service_result import localized_message


def directline_request(path, method, token, body=None, *, api_url, logger):
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    payload = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f"{api_url}/{path}", data=payload, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        action_key = (
            "provider.studio.action.tokenGenerate" if path == "tokens/generate" else
            "provider.studio.action.tokenRefresh" if path == "tokens/refresh" else
            "provider.studio.action.conversationStart" if path == "conversations" else
            "provider.studio.action.messageSend" if method == "POST" else
            "provider.studio.action.activityRead"
        )
        error_code = None
        try:
            error_body = json.loads(exc.read(16384).decode("utf-8"))
            error = error_body.get("error", {})
            if not isinstance(error, dict):
                error = error_body
            candidate = error.get("code")
            if isinstance(candidate, str) and re.fullmatch(
                r"[A-Za-z0-9_.-]{1,80}", candidate
            ):
                error_code = candidate
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
        logger.warning(
            "Direct Line ha rifiutato %s durante %s (HTTP %s, codice %s)",
            method, action_key, exc.code, error_code or "non disponibile",
        )
        key = (
            "provider.studio.error.tokenRejected" if exc.code == 401 else
            "provider.studio.error.httpCode" if error_code else
            "provider.studio.error.http"
        )
        parameters = {"action": localized_message(action_key)}
        if exc.code != 401:
            parameters["status"] = exc.code
            if error_code:
                parameters["code"] = error_code
        raise LocalizedDirectLineError(
            key, parameters, status_code=exc.code, error_code=error_code,
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.warning("Connessione Direct Line non riuscita")
        raise LocalizedDirectLineError("provider.studio.error.unreachable") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LocalizedDirectLineError("provider.studio.error.invalidResponse") from exc
