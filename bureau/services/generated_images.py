"""Private, content-addressed previews rebuilt from native generation events."""

import base64
import hashlib
import re
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from bureau.core.providers import valid_session_id


MAX_BYTES = 32 * 1024 * 1024
GENERATED_NAME = re.compile(r"generated-[0-9a-f]{64}\.(png|jpg|webp)")


def image_format(data):
    if (len(data) >= 33 and data.startswith(b"\x89PNG\r\n\x1a\n")
            and data[12:16] == b"IHDR" and data[-8:-4] == b"IEND"):
        return "png"
    if data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"):
        return "jpg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    raise ValueError("Unsupported generated image")


def native_image(root, chat_id, source, subdir):
    """Never follow arbitrary paths returned by a model or a transcript."""
    if not isinstance(source, str) or not source or not valid_session_id(chat_id):
        return None
    if source.startswith("file:"):
        url = urlsplit(source)
        if url.netloc:
            return None
        source = re.sub(r"^/([A-Za-z]:/)", r"\1", unquote(url.path))
    directory = root.resolve() / chat_id / subdir
    path = Path(source)
    if not path.is_absolute():
        path = directory / path
    if path.parent != directory or directory.resolve() != directory or path.resolve() != path:
        return None
    if path.is_file() and not path.is_symlink():
        with path.open("rb") as stream:
            return stream.read(MAX_BYTES + 1)
    return None


class GeneratedImages:
    def __init__(self, root, logger):
        self.root = root
        self.logger = logger

    def path(self, chat_id, filename):
        if not valid_session_id(chat_id) or not GENERATED_NAME.fullmatch(filename):
            return None
        path = self.root / chat_id / filename
        if path.resolve() != self.root.parent.resolve() / self.root.name / chat_id / filename:
            return None
        return path

    def discard(self, chat_id):
        if not valid_session_id(chat_id):
            return
        directory = self.root / chat_id
        try:
            if (directory.resolve() == self.root.parent.resolve() / self.root.name / chat_id
                    and directory.is_dir()):
                for path in directory.iterdir():
                    if GENERATED_NAME.fullmatch(path.name):
                        path.unlink(missing_ok=True)
                directory.rmdir()
        except (OSError, RuntimeError) as exc:
            self.logger.warning("Cannot remove generated images for %s: %s", chat_id, exc)

    def message(self, chat_id, *, encoded=None, source=None, root=None, subdir="", timestamp=None,
                prompt=None, model=None, quality=None, credits=None, size=None):
        try:
            if isinstance(encoded, str) and encoded:
                if len(encoded) > MAX_BYTES * 4 // 3 + 128:
                    raise ValueError("Generated image too large")
                if encoded.startswith("data:image/"):
                    encoded = encoded.partition(";base64,")[2]
                data = base64.b64decode(encoded, validate=True)
            else:
                data = native_image(root, chat_id, source, subdir) if root else None
            if not data or len(data) > MAX_BYTES:
                raise ValueError("Missing or oversized generated image")
            extension = image_format(data)
            digest = hashlib.sha256(data).hexdigest()
            name = f"generated-{digest}.{extension}"
            path = self.path(chat_id, name)
            if path is None:
                raise ValueError("Invalid generated image path")
            if not path.is_file():
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with tempfile.TemporaryDirectory(dir=path.parent) as staging:
                    temporary = Path(staging) / name
                    temporary.write_bytes(data)
                    temporary.replace(path)
        except (OSError, ValueError, RuntimeError) as exc:
            self.logger.warning("Generated image unavailable for %s: %s", chat_id, exc)
            return None
        if extension == "png":
            size = f"{int.from_bytes(data[16:20], 'big')}×{int.from_bytes(data[20:24], 'big')}"
        details = {"format": extension.upper()}
        for key, value in (("model", model), ("quality", quality), ("size", size), ("prompt", prompt)):
            if isinstance(value, str) and value.strip():
                details[key] = value[:8000]
        if isinstance(credits, (int, float)) and 0 <= credits < 1e18:
            details["credits"] = credits / 1e9
        url = f"/api/chats/{chat_id}/images/{name}"
        return {
            "role": "image", "content": f"![]({url})", "image_url": url,
            "generation": details, "model": None, "ts": timestamp, "event_id": None,
        }
