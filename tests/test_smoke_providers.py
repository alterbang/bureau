import isolated_env
import http.client
import unittest
import urllib.error
from unittest.mock import MagicMock, call, patch

from utilities.smoke_providers import BureauClient, SmokeTestError, run_provider


class BureauClientTests(unittest.TestCase):
    def setUp(self):
        self.client = BureauClient.__new__(BureauClient)
        self.client.base_url = "https://localhost:7891"
        self.client.origin = self.client.base_url
        self.client.opener = MagicMock()

    def test_transport_errors_while_reading_response_are_reported(self):
        for error in (
            ConnectionResetError("connessione interrotta"),
            http.client.IncompleteRead(b"partial", 1),
        ):
            with self.subTest(error=type(error).__name__):
                response = MagicMock()
                response.__enter__.return_value = response
                response.geturl.return_value = self.client.base_url + "/api/chats/chat-1"
                response.read.side_effect = error
                self.client.opener.open.return_value = response
                with self.assertRaisesRegex(
                    SmokeTestError, "DELETE /api/chats/chat-1"
                ) as raised:
                    self.client.request("/api/chats/chat-1", method="DELETE")
                self.assertIs(raised.exception.__cause__, error)

    def test_transport_errors_while_reading_http_error_are_reported(self):
        response = urllib.error.HTTPError(
            self.client.base_url + "/api/chats/chat-1", 503, "errore", {}, None,
        )
        response.read = MagicMock(side_effect=ConnectionResetError("reset"))
        self.client.opener.open.side_effect = response
        with self.assertRaisesRegex(SmokeTestError, "DELETE /api/chats/chat-1"):
            self.client.request("/api/chats/chat-1", method="DELETE")

    def test_abort_posts_without_a_body_and_waits_for_the_job(self):
        response = self.client.opener.open.return_value
        response.__enter__.return_value = response
        response.geturl.return_value = self.client.base_url + "/api/chat/jobs/job-1/abort"
        response.status = 202
        response.read.return_value = b'{"abort_state":"requested"}'
        with patch.object(self.client, "wait_for_job") as wait:
            self.assertIs(self.client.abort("job-1"), wait.return_value)
        wait.assert_called_once_with("job-1", timeout=120)
        request = self.client.opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertIsNone(request.data)


class RunProviderTests(unittest.TestCase):
    def test_cleanup_failure_retains_results_and_identifies_chat(self):
        client = MagicMock()
        client.require_success.side_effect = [
            {"chat_id": "chat-1"},
            SmokeTestError("connessione interrotta"),
        ]
        client.start_job.side_effect = ["job-1", "job-2"]
        client.wait_for_job.return_value = {"status": "done"}

        label, checks = run_provider(
            client, {"id": "test", "capabilities": []}, ["ask"],
        )

        self.assertEqual(label, "test")
        self.assertIn(("primo prompt", "OK"), checks)
        self.assertIn(("ripresa chat", "OK"), checks)
        cleanup = dict(checks)["eliminazione chat"]
        self.assertTrue(cleanup.startswith("ERRORE:"))
        self.assertIn("chat-1", cleanup)
        self.assertEqual(client.require_success.call_args_list, [
            call("/api/new-chat", method="POST", json_body={"provider": "test"}),
            call("/api/chats/chat-1", method="DELETE"),
        ])


if __name__ == "__main__":
    unittest.main()
