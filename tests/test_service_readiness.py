import isolated_env
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from utilities.wait_for_service import main, wait_for_service


class ServiceReadinessTests(unittest.TestCase):
    def test_accepts_bureau_login_page_as_running_service(self):
        with patch("utilities.wait_for_service.HTTPSConnection") as https:
            connection = https.return_value
            connection.getresponse.return_value.status = 200
            connection.getresponse.return_value.read.return_value = b'<form id="loginForm">'
            wait_for_service(timeout=1)
            self.assertEqual(https.call_args.args, ("127.0.0.1", 7891))
            connection.request.assert_called_once_with("GET", "/login.html")
            connection.close.assert_called_once()

    def test_probe_cli_uses_the_configured_port(self):
        with (
            patch("utilities.wait_for_service.Config.from_environment",
                  return_value=SimpleNamespace(tls_port=8443)),
            patch("utilities.wait_for_service.HTTPSConnection") as https,
            patch("sys.argv", ["wait_for_service.py", "--timeout", "1"]),
        ):
            response = https.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'<form id="loginForm">'
            self.assertEqual(main(), 0)
            self.assertEqual(https.call_args.args, ("127.0.0.1", 8443))

    def test_rejects_an_unrelated_https_service(self):
        with patch("utilities.wait_for_service.HTTPSConnection") as https, patch(
            "utilities.wait_for_service.time.monotonic", side_effect=[0, 0, 1, 1]
        ):
            response = https.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b"<title>Another service</title>"
            with self.assertRaisesRegex(TimeoutError, "unexpected login response"):
                wait_for_service(timeout=1)

    def test_times_out_and_reports_last_connection_error(self):
        with patch("utilities.wait_for_service.HTTPSConnection") as https, patch(
            "utilities.wait_for_service.time.monotonic", side_effect=[0, 0, 1, 1]
        ):
            https.return_value.request.side_effect = OSError("connection refused")
            with self.assertRaisesRegex(TimeoutError, "connection refused"):
                wait_for_service(timeout=1)


if __name__ == "__main__":
    unittest.main()
