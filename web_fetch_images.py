"""Ricostruzione delle anteprime SVG restituite dallo strumento `web_fetch`.

Modulo foglia: non importa `app.py`, non legge costanti di configurazione e non
dipende dal livello web. Vedere la struttura dei moduli in docs/ARCHITECTURE.md.
"""

import hashlib
import logging
import re
import xml.etree.ElementTree as ET

logger = logging.getLogger(__name__)


class WebFetchImages:
    MAX_SIZE = 1024 * 1024
    SVG_TAGS = {
        "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline",
        "polygon", "defs", "linearGradient", "radialGradient", "stop",
        "clipPath", "mask", "pattern", "title", "desc", "text", "tspan", "use",
    }

    def __init__(self, chat_id):
        self.chat_id = chat_id
        self.requests = {}
        self.fragments = {}
        self.assets = {}
        self.shown = set()

    def observe(self, kind, data, timestamp=""):
        if kind == "user.message":
            self.requests.clear()
            self.fragments.clear()
            self.shown.clear()
            return None
        call_id = data.get("toolCallId")
        if kind == "tool.execution_start" and data.get("toolName") == "web_fetch":
            args = data.get("arguments")
            if isinstance(call_id, str) and isinstance(args, dict):
                self.requests[call_id] = args
                if isinstance(args.get("url"), str) and args.get("start_index", 0) == 0:
                    self.fragments.pop(args["url"], None)
            return None
        if (kind != "tool.execution_complete" or not isinstance(call_id, str)
                or call_id not in self.requests):
            return None
        args = self.requests.pop(call_id)
        url = args.get("url")
        offset = args.get("start_index", 0)
        result = data.get("result")
        text = result.get("content") if isinstance(result, dict) else None
        if (data.get("success") is not True or not isinstance(url, str)
                or not isinstance(text, str) or len(text) > self.MAX_SIZE
                or type(offset) is not int or not 0 <= offset < self.MAX_SIZE):
            return None
        marker = f"Contents of {url}:\n"
        body = text.split(marker, 1)[1] if marker in text else text
        body = re.sub(
            r"\n\n<note>Content truncated\..*</note>\s*$", "", body, flags=re.DOTALL,
        )
        if offset == 0 and not re.match(r"\s*(?:<\?xml[^>]*>\s*)?<svg[\s>]", body):
            return None
        parts = self.fragments.setdefault(url, {})
        parts[offset] = body
        content = ""
        for start, part in sorted(parts.items()):
            if start != len(content):
                return None
            content += part
            if len(content.encode("utf-8")) > self.MAX_SIZE:
                logger.warning("Anteprima SVG web_fetch troppo grande")
                return None
        if not content.rstrip().endswith("</svg>") and not content.rstrip().endswith("/>"):
            return None
        try:
            if re.search(r"<!DOCTYPE|<!ENTITY|<\?(?!xml\s)", content, re.IGNORECASE):
                raise ValueError("dichiarazioni XML non consentite")
            root = ET.fromstring(content)
            for element in root.iter():
                tag = element.tag.removeprefix("{http://www.w3.org/2000/svg}")
                if tag not in self.SVG_TAGS or (element is root and tag != "svg"):
                    raise ValueError("elemento SVG non consentito")
                for key, value in element.attrib.items():
                    name = key.rsplit("}", 1)[-1].lower()
                    if (name.startswith("on") or name in {"style", "base"}
                            or (name == "href" and not value.startswith("#"))
                            or ("url(" in value.lower() and not re.fullmatch(
                                r"url\(\s*['\"]?#[\w.-]+['\"]?\s*\)", value,
                            ))):
                        raise ValueError("attributo SVG non consentito")
        except (ET.ParseError, ValueError) as exc:
            logger.warning("Anteprima SVG web_fetch non disponibile: %s", exc)
            return None
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        self.assets[digest] = content
        if digest in self.shown:
            return None
        self.shown.add(digest)
        source = f"/api/chats/{self.chat_id}/images/web-fetch-{digest}.svg"
        return {
            "role": "image", "content": f"![Immagine da web_fetch]({source})",
            "image_url": source, "model": None, "ts": timestamp, "event_id": None,
        }
