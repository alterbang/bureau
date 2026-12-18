"""Wait until Bureau responds over its local HTTPS endpoint."""

import argparse
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
import ssl
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bureau.core.config import Config, DEFAULT_TLS_PORT

LOGIN_PATH = "/login.html"


def wait_for_service(timeout, port=DEFAULT_TLS_PORT):
    # Loopback probe only: the CA may not be trusted on a fresh install.
    context = ssl._create_unverified_context()
    deadline = time.monotonic() + timeout
    last_error = "no response"
    while (remaining := deadline - time.monotonic()) > 0:
        connection = HTTPSConnection("127.0.0.1", port, context=context, timeout=min(2, remaining))
        try:
            connection.request("GET", LOGIN_PATH)
            response = connection.getresponse()
            if response.status == 200 and b'id="loginForm"' in response.read(16384):
                return
            last_error = f"unexpected login response (HTTP {response.status})"
        except (OSError, HTTPException) as error:
            last_error = str(error)
        finally:
            connection.close()
        time.sleep(max(0, min(1, deadline - time.monotonic())))
    raise TimeoutError(f"Bureau did not respond at https://127.0.0.1:{port}{LOGIN_PATH}: {last_error}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()
    port = Config.from_environment().tls_port
    wait_for_service(args.timeout, port)
    print(f"Bureau is responding at https://127.0.0.1:{port}{LOGIN_PATH}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (TimeoutError, ValueError) as error:
        print(error, file=sys.stderr)
        raise SystemExit(1)
