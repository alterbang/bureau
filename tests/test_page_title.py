import isolated_env
import tempfile
import unittest
from unittest.mock import patch


class PageTitleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        self.client = isolated_env.test_client(self.backend)

    def page(self, path, authenticated=False):
        if authenticated:
            isolated_env.login(self.client)
        with patch.object(self.backend.socket, "gethostname", return_value="host-di-prova"):
            return self.client.get(path)

    def assert_titled(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["Content-Type"])
        text = response.text
        self.assertNotIn("{{hostname}}", text)
        self.assertRegex(text, r"<title(?:\s[^>]*)?>[^<]*@host-di-prova</title>")
        self.assertEqual(text.count("@host-di-prova"), 2)

    def test_login_page_shows_server_hostname(self):
        self.assert_titled(self.page("/login.html"))

    def test_chat_page_shows_server_hostname(self):
        self.assert_titled(self.page("/", authenticated=True))
        self.assert_titled(self.page("/index.html", authenticated=True))

    def test_hostname_is_escaped(self):
        with patch.object(self.backend.socket, "gethostname", return_value="<b>x&y"):
            text = self.client.get("/login.html").text
        self.assertIn("@&lt;b&gt;x&amp;y", text)
        self.assertNotIn("<b>x", text)


if __name__ == "__main__":
    unittest.main()
