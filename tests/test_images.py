import isolated_env
import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
import uuid
from unittest.mock import patch

from fake_sdk import FakeSdk
from web_fetch_images import WebFetchImages

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a8uoAAAAASUVORK5CYII="
)


class ImageResponseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        def image_reply(request, prompt):
            folder = self.backend.SESSION_STATE_DIR / request.chat_id / "files"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "risposta.png").write_bytes(PNG_BYTES)
            return f"![Diagramma](/api/chats/{request.chat_id}/images/risposta.png)"

        FakeSdk(self.backend, reply=image_reply).install(self, streaming=True)
        self.chat_id = str(uuid.uuid4())
        self.directory = self.backend.SESSION_STATE_DIR / self.chat_id / "files"
        self.directory.mkdir(parents=True)
        self.png = PNG_BYTES
        (self.directory / "diagramma.png").write_bytes(self.png)
        self.url = f"/api/chats/{self.chat_id}/images/"
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def test_images_require_login_and_have_private_headers(self):
        anonymous = isolated_env.test_client(self.backend)
        response = anonymous.get(self.url + "diagramma.png")
        self.assertEqual(response.status_code, 401)
        self.assertIn("error", response.json())
        response = self.client.get(self.url + "diagramma.png")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, self.png)
        self.assertEqual(response.headers["Content-Type"].split(";", 1)[0], "image/png")
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

    def test_local_image_file_url_is_private_and_works_outside_session(self):
        image = Path(self.home.name) / "immagine locale.png"
        image.write_bytes(self.png)
        params = {"source": image.as_uri()}
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.get("/api/local-image", params=params).status_code, 401)
        response = self.client.get("/api/local-image", params=params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, self.png)
        self.assertEqual(response.headers["Content-Type"].split(";", 1)[0], "image/png")
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["Content-Security-Policy"], "default-src 'none'; sandbox")

    def test_local_image_markdown_survives_history_reload(self):
        image = Path(self.home.name) / "edited.png"
        image.write_bytes(self.png)
        content = f"![Edited]({image.as_uri()})"
        events = [
            {"type": "user.message", "data": {"content": "Edit image"}},
            {"type": "assistant.message", "data": {"content": content}},
        ]
        (self.directory.parent / "events.jsonl").write_text(
            "".join(json.dumps(event) + "\n" for event in events), encoding="utf-8",
        )
        history = self.client.get(f"/api/chats/{self.chat_id}").json()
        self.assertIn(content, [message["content"] for message in history])
        self.assertEqual(
            self.client.get("/api/local-image", params={"source": image.as_uri()}).content,
            self.png,
        )

    def test_local_images_reject_remote_paths_active_content_and_bad_data(self):
        invalid = Path(self.home.name) / "invalid.png"
        invalid.write_text("<svg><script>alert(1)</script></svg>")
        svg = Path(self.home.name) / "active.svg"
        svg.write_text("<svg/>")
        for source in (
            "file://remote/image.png", "https://example.com/image.png",
            "file:relative.png", "file:////server/share/image.png",
            invalid.as_uri(), svg.as_uri(), invalid.as_uri() + "?x=1",
            invalid.as_uri() + "#fragment", (invalid.parent / "missing.png").as_uri(),
        ):
            with self.subTest(source=source):
                response = self.client.get("/api/local-image", params={"source": source})
                self.assertIn(response.status_code, (404, 415))
                self.assertIn("error", response.json())

    def test_local_images_support_gif_and_enforce_size_limit(self):
        image = Path(self.home.name) / "animation.gif"
        image.write_bytes(base64.b64decode(
            "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
        ))
        params = {"source": image.as_uri()}
        response = self.client.get("/api/local-image", params=params)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"].split(";", 1)[0], "image/gif")
        with patch("bureau.services.chat_images.MAX_BYTES", 8):
            self.assertEqual(self.client.get("/api/local-image", params=params).status_code, 415)

    def test_local_image_rejects_symlink(self):
        image = Path(self.home.name) / "target-local.png"
        image.write_bytes(self.png)
        link = Path(self.home.name) / "link-local.png"
        try:
            link.symlink_to(image)
        except OSError as error:
            if os.name == "nt" and getattr(error, "winerror", None) == 1314:
                self.skipTest("Creazione dei symlink non autorizzata da Windows")
            raise
        self.assertEqual(
            self.client.get("/api/local-image", params={"source": link.as_uri()}).status_code,
            404,
        )

    def test_nested_paths_and_encoded_filenames(self):
        nested = self.directory / "sotto"
        nested.mkdir()
        (nested / "immagine uno.PNG").write_bytes(self.png)
        response = self.client.get(self.url + "sotto/immagine%20uno.PNG")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"].split(";", 1)[0], "image/png")

    def test_missing_invalid_and_active_formats_return_json_errors(self):
        (self.directory / "pagina.html").write_text("<script>alert(1)</script>")
        (self.directory / "diagramma.svg").write_text("<svg/>")
        for filename, status in [
            ("assente.png", 404), ("pagina.html", 415), ("diagramma.svg", 415)
        ]:
            with self.subTest(filename=filename):
                response = self.client.get(self.url + filename)
                self.assertEqual(response.status_code, status)
                self.assertIn("error", response.json())
        self.assertEqual(
            self.client.get("/api/chats/non-valida/images/x.png").status_code, 400
        )

    def test_traversal_paths_are_rejected(self):
        (self.directory.parent / "privata.png").write_bytes(self.png)
        response = self.client.get(self.url + "%2e%2e/privata.png")
        self.assertEqual(response.status_code, 404)
        self.assertIn("error", response.json())

    def test_symlink_escapes_are_rejected(self):
        outside = Path(self.home.name) / "privata.png"
        outside.write_bytes(self.png)
        other_id = str(uuid.uuid4())
        linked_id = str(uuid.uuid4())
        linked_session = self.backend.SESSION_STATE_DIR / linked_id
        linked_session.mkdir()
        try:
            (self.directory / "link.png").symlink_to(outside)
            (self.backend.SESSION_STATE_DIR / other_id).symlink_to(
                self.directory.parent, target_is_directory=True,
            )
            (linked_session / "files").symlink_to(
                self.directory, target_is_directory=True,
            )
        except OSError as error:
            if os.name == "nt" and getattr(error, "winerror", None) == 1314:
                self.skipTest("Creazione dei symlink non autorizzata da Windows")
            raise

        response = self.client.get(self.url + "link.png")
        self.assertEqual(response.status_code, 404)
        self.assertIn("error", response.json())
        self.assertEqual(self.client.get(
            f"/api/chats/{other_id}/images/diagramma.png"
        ).status_code, 404)
        self.assertEqual(self.client.get(
            f"/api/chats/{linked_id}/images/diagramma.png"
        ).status_code, 404)

    def test_generated_images_reject_untrusted_paths_and_active_content(self):
        cache = self.backend.GENERATED_IMAGES
        folder = self.directory.parent / "images"
        folder.mkdir()
        outside = self.directory / "diagramma.png"
        cases = [
            {"source": str(outside)}, {"source": "../files/diagramma.png"},
            {"source": "file://remote/image.png"},
            {"encoded": base64.b64encode(b"<svg/>").decode()},
            {"encoded": "invalid!"},
        ]
        for case in cases:
            with self.subTest(case=case):
                self.assertIsNone(cache.message(
                    self.chat_id, root=self.backend.SESSION_STATE_DIR, subdir="images", **case,
                ))
        name = f"generated-{'a' * 64}.png"
        directory = cache.root / self.chat_id
        directory.mkdir(parents=True)
        try:
            (directory / name).symlink_to(outside)
        except OSError as error:
            if os.name == "nt" and getattr(error, "winerror", None) == 1314:
                self.skipTest("Symlink creation not allowed")
            raise
        self.assertEqual(self.client.get(self.url + name).status_code, 404)

    def test_legacy_reminder_is_hidden_without_rewriting_native_history(self):
        content = "Crea un diagramma" + self.backend.legacy_image_response_suffix(self.chat_id)
        events_path = self.directory.parent / "events.jsonl"
        native = json.dumps({"type": "user.message", "data": {"content": content}}) + "\n"
        events_path.write_text(native)
        history = self.client.get(f"/api/chats/{self.chat_id}").json()
        self.assertEqual(history[0]["content"], "Crea un diagramma")
        self.assertEqual(events_path.read_text(), native)

    def fetch_events(self, content, offset=0, call_id="fetch", success=True):
        url = "https://example.com/logo.svg"
        return [
            {"type": "tool.execution_start", "data": {
                "toolName": "web_fetch", "toolCallId": call_id,
                "arguments": {"url": url, "raw": True, "start_index": offset},
            }},
            {"type": "tool.execution_complete", "data": {
                "toolCallId": call_id, "success": success,
                "result": {"content": f"Here is the raw content:\nContents of {url}:\n{content}"},
            }},
        ]

    def write_fetch_history(self, events):
        path = self.directory.parent / "events.jsonl"
        path.write_text("".join(json.dumps(event) + "\n" for event in [
            {"type": "user.message", "data": {"content": "Mostra i loghi"}}, *events,
        ]))
        return path

    def test_web_fetch_svg_is_an_authenticated_expandable_history_image(self):
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M0 0h24v24z"/></svg>'
        path = self.write_fetch_history(self.fetch_events(svg))
        original = path.read_bytes()
        history = self.client.get(f"/api/chats/{self.chat_id}").json()
        self.assertEqual([item["role"] for item in history], ["user", "tool", "image"])
        image = history[-1]
        self.assertIn(image["image_url"], image["content"])
        self.assertNotIn("<svg", json.dumps(history))
        self.assertNotIn("usage", image)
        self.assertIsNone(image["event_id"])
        self.assertEqual(isolated_env.test_client(self.backend).get(image["image_url"]).status_code, 401)
        with patch.object(self.backend.urllib.request, "urlopen",
                          side_effect=AssertionError("Non riscaricare gli URL")):
            response = self.client.get(image["image_url"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode(), svg)
        self.assertEqual(response.headers["Content-Type"].split(";", 1)[0], "image/svg+xml")
        self.assertEqual(response.headers["Content-Security-Policy"], "default-src 'none'; sandbox")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(self.directory.iterdir()), [self.directory / "diagramma.png"])
        missing = image["image_url"].replace(self.chat_id, str(uuid.uuid4()))
        self.assertEqual(self.client.get(missing).status_code, 404)

    def test_web_fetch_svg_fragments_are_joined_once_without_gaps(self):
        svg = '<svg xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="a"><stop stop-color="#fff"/></linearGradient></defs><path fill="url(#a)" d="M0 0h20v20z"/></svg>'
        first = svg[:70] + "\n\n<note>Content truncated. Call the fetch tool with a start_index of 70 to get more content.</note>"
        events = self.fetch_events(first)
        self.write_fetch_history(events)
        self.assertNotIn("image", [m["role"] for m in self.client.get(f"/api/chats/{self.chat_id}").json()])
        events += self.fetch_events(svg[70:], offset=70, call_id="continuation")
        events += self.fetch_events(svg, call_id="duplicate")
        self.write_fetch_history(events)
        images = [m for m in self.client.get(f"/api/chats/{self.chat_id}").json() if m["role"] == "image"]
        self.assertEqual(len(images), 1)
        self.assertEqual(self.client.get(images[0]["image_url"]).content.decode(), svg)
        self.write_fetch_history(
            self.fetch_events(first)
            + self.fetch_events(svg[71:], offset=71, call_id="gap")
        )
        self.assertNotIn("image", [m["role"] for m in self.client.get(f"/api/chats/{self.chat_id}").json()])

    def test_web_fetch_rejects_active_invalid_and_unrelated_content(self):
        for content in (
            '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
            '<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg"><use href="https://example.com/private"/></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg"><path fill="url(https://example.com)"/></svg>',
            '<svg xmlns="http://www.w3.org/2000/svg" style="background:url(https://example.com)"/>',
            '<svg xmlns="http://www.w3.org/2000/svg"><path></svg>',
            '<?xml-stylesheet href="https://example.com/style.css"?><svg/>',
            '<!DOCTYPE svg [<!ENTITY x "contenuto">]><svg>&x;</svg>',
            '<html><body>Non è un SVG</body></html>',
            '<svg>' + " " * WebFetchImages.MAX_SIZE + '</svg>',
        ):
            with self.subTest(content=content[:90]):
                self.write_fetch_history(self.fetch_events(content))
                history = self.client.get(f"/api/chats/{self.chat_id}").json()
                self.assertNotIn("image", [m["role"] for m in history])
        for events in (
            self.fetch_events("<svg/>", success=False),
            [{**event, "agentId": "child"} for event in self.fetch_events("<svg/>")],
            self.fetch_events("<svg/>")[1:],
        ):
            self.write_fetch_history(events)
            self.assertNotIn("image", [m["role"] for m in self.client.get(f"/api/chats/{self.chat_id}").json()])

    def test_web_fetch_does_not_reuse_fragments_from_another_fetch(self):
        svg = "<svg><title>Prima</title></svg>"
        first = self.fetch_events(svg[:17], call_id="first")
        second = self.fetch_events("<svg><title>Nuova", call_id="second")
        self.write_fetch_history(
            first + self.fetch_events(svg[17:], offset=17, call_id="tail") + second
        )
        history = self.client.get(f"/api/chats/{self.chat_id}").json()
        self.assertEqual(len([m for m in history if m["role"] == "image"]), 1)

    def test_sdk_receives_the_message_without_image_instructions(self):
        async def native_events(*args, **kwargs):
            yield {
                "type": "sdk.message", "content": "Ciao", "model": "gpt-test", "ts": None,
            }
        with patch.object(
            self.backend.sdk_manager, "stream_events", side_effect=native_events
        ) as stream:
            response = self.client.post("/api/chat/stream", data={"message": "ciao"})
            events = [
                json.loads(line.removeprefix("data: "))
                for line in response.text.splitlines()
                if line.startswith("data: ")
            ]
        self.assertEqual(events[-1]["type"], "done")
        stream.assert_called_once()
        self.assertEqual(stream.call_args.args[1], "ciao")

    def test_streaming_reply_keeps_images_in_history(self):
        chat_id = str(uuid.uuid4())
        response = self.client.post("/api/chat/stream", data={
            "chat_id": chat_id, "message": "Crea un diagramma",
            "permissions": '["all"]',
        })
        self.assertEqual(response.status_code, 200)
        events = [
            json.loads(line.removeprefix("data: "))
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
        result = events[-1]
        self.assertEqual(result["type"], "done")
        image_url = f"/api/chats/{chat_id}/images/risposta.png"
        self.assertEqual(result["reply"], f"![Diagramma]({image_url})")
        image = self.client.get(image_url)
        self.assertEqual(image.status_code, 200)
        self.assertEqual(image.content, self.png)
        history = self.client.get(f"/api/chats/{chat_id}").json()
        self.assertEqual(history[0]["content"], "Crea un diagramma")
        self.assertEqual(history[1]["content"], result["reply"])
        native = (self.backend.SESSION_STATE_DIR / chat_id / "events.jsonl").read_text()
        user_events = [
            json.loads(line) for line in native.splitlines()
            if json.loads(line)["type"] == "user.message"
        ]
        self.assertEqual([event["data"]["content"] for event in user_events],
                         ["Crea un diagramma"])


if __name__ == "__main__":
    unittest.main()
