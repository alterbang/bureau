"""Correlate native tool calls with saved images in live and replayed turns."""

import re
from urllib.parse import unquote

from web_fetch_images import WebFetchImages


class CopilotImages:
    def __init__(self, chat_id, session_state, generated):
        self.chat_id = chat_id
        self.session_state = session_state
        self.generated = generated
        self.fetch = WebFetchImages(chat_id)
        self.calls = {}
        self.saved = set()

    def reply(self, content):
        if not self.saved or not isinstance(content, str):
            return content

        def replace(match):
            path = unquote(match[2]).replace("\\", "/")
            if path in self.saved or path.lstrip("/") in self.saved:
                return match[1] if match[0] == content.strip() else ""
            return match[0]

        return re.sub(r"!\[([^\]\n]*)\]\(file://([^)\n]+)\)", replace, content).strip()

    def observe(self, kind, data, timestamp=None):
        call_id = data.get("toolCallId")
        if kind == "user.message":
            self.calls.clear()
            self.saved.clear()
        if (kind == "tool.execution_start" and data.get("toolName") == "image_generation"
                and isinstance(call_id, str)):
            self.calls[call_id] = data.get("arguments")
        if kind != "tool.execution_complete" or not isinstance(call_id, str) or call_id not in self.calls:
            return self.fetch.observe(kind, data, timestamp or "")
        args = self.calls.pop(call_id)
        result = data.get("result")
        if data.get("success") is not True or not isinstance(result, dict):
            return None
        structured = result.get("structuredContent")
        info = structured.get("imageGeneration") if isinstance(structured, dict) else None
        if not isinstance(info, dict):
            return None
        images = info.get("images")
        if not isinstance(images, list) or not images or not isinstance(images[0], dict):
            return None
        image = images[0]
        index = image.get("contentIndex", 0)
        contents = result.get("contents") or result.get("binaryResultsForLlm")
        encoded = None
        if (isinstance(contents, list) and isinstance(index, int) and 0 <= index < len(contents)
                and isinstance(contents[index], dict)):
            encoded = contents[index].get("data")
        usage = data.get("toolUsage")
        model = info.get("requestedModel")
        cost = usage.get("copilotUsage") if isinstance(usage, dict) else None
        name = (model.get("name") or model.get("id")) if isinstance(model, dict) else None
        message = self.generated.message(
            self.chat_id, timestamp=timestamp, encoded=encoded,
            source=image.get("savedPath"), root=self.session_state, subdir="images",
            prompt=args.get("prompt") if isinstance(args, dict) else None,
            model=name or (usage.get("model") if isinstance(usage, dict) else None),
            quality=info.get("quality"), size=info.get("size"),
            credits=cost.get("totalNanoAiu") if isinstance(cost, dict) else None,
        )
        if message and isinstance(image.get("savedPath"), str):
            self.saved.add(image["savedPath"].replace("\\", "/"))
        return message
