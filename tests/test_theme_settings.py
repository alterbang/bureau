import isolated_env
import tempfile
import unittest


class ThemeSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("DELETE FROM bureau_settings WHERE key = 'theme_settings'")
            db.commit()
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def test_defaults_and_partial_updates_persist(self):
        response = self.client.get("/api/theme/settings")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(response.json()["theme"], self.backend.THEME_DEFAULTS)

        put = self.client.put(
            "/api/theme/settings",
            json={
                "color_theme": "emerald",
                "custom_accent": "#11AA77",
                "glass_blur": 24,
                "bg_opacity": 45,
                "animation_profile": "cinema",
                "hide_watermark": True,
                "watermark_opacity": 7,
                "background_style": "custom",
                "custom_background": "data:image/png;base64,AAAA",
            },
        )
        self.assertEqual(put.status_code, 200)
        self.assertEqual(put.json()["theme"]["color_theme"], "emerald")
        self.assertEqual(put.json()["theme"]["custom_accent"], "#11aa77")
        self.assertEqual(put.json()["theme"]["glass_blur"], 24)
        self.assertEqual(put.json()["theme"]["bg_opacity"], 45)
        self.assertEqual(put.json()["theme"]["animation_profile"], "cinema")
        self.assertTrue(put.json()["theme"]["hide_watermark"])
        self.assertEqual(put.json()["theme"]["watermark_opacity"], 7)
        self.assertEqual(put.json()["theme"]["background_style"], "custom")
        self.assertEqual(put.json()["theme"]["custom_background"], "data:image/png;base64,AAAA")

        fetched = self.client.get("/api/theme/settings")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["theme"], put.json()["theme"])

        cleared = self.client.put(
            "/api/theme/settings",
            json={"background_style": "custom", "custom_background": None},
        )
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(cleared.json()["theme"]["background_style"], "aurora")

    def test_rejects_invalid_and_unauthenticated_requests(self):
        for payload in (
            "invalid",
            {"color_theme": "unknown"},
            {"custom_accent": "red"},
            {"background_style": "invalid"},
            {"custom_background": "https://example.com/bg.png"},
            {"glass_blur": 99},
            {"glass_blur": True},
            {"bg_opacity": -1},
            {"animation_profile": "bounce"},
            {"hide_watermark": "true"},
            {"hide_watermark": 1},
            {"watermark_opacity": 0},
            {"watermark_opacity": 11},
            {"watermark_opacity": True},
        ):
            with self.subTest(payload=payload):
                self.assertEqual(
                    self.client.put("/api/theme/settings", json=payload).status_code, 400
                )
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.get("/api/theme/settings").status_code, 401)
        self.assertEqual(anonymous.put("/api/theme/settings", json={}).status_code, 401)

    def test_corrupt_persisted_value_is_reported(self):
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("INSERT INTO bureau_settings VALUES ('theme_settings', '{not-json')")
            db.commit()
        self.assertEqual(self.client.get("/api/theme/settings").status_code, 503)

    def test_validation_error_follows_instance_language(self):
        self.client.put("/api/language", json={"language": "en"})
        english = self.client.put(
            "/api/theme/settings", json={"color_theme": "unknown"},
        )
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.put(
            "/api/theme/settings", json={"color_theme": "unknown"},
        )
        self.assertEqual(english.status_code, 400)
        self.assertEqual(italian.status_code, 400)
        self.assertEqual(english.json()["error"], "Invalid color theme")
        self.assertEqual(italian.json()["error"], "Tema colore non valido")
        self.assertEqual(english.json()["code"], italian.json()["code"])


if __name__ == "__main__":
    unittest.main()
