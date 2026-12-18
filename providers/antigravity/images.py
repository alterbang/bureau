"""Extract images from ACP messages and generate_image tool updates."""

import re


class AcpImages:
    def __init__(self, manager, chat_id):
        self.manager = manager
        self.chat_id = chat_id
        self.calls = {}
        self.seen = set()
        self.text = ""

    def from_text(self, text):
        return self.observe({"sessionUpdate": "agent_message_chunk",
                             "content": {"type": "text", "text": text}})

    def observe(self, update):
        kind = update.get("sessionUpdate")
        content = update.get("content")
        prompt = None
        if kind == "user_message_chunk":
            self.seen.clear()
            self.calls.clear()
            self.text = ""
            return []
        if kind == "agent_message_chunk":
            if isinstance(content, dict) and content.get("type") == "text":
                self.text += content.get("text") or ""
                if ")" not in self.text:
                    self.text = self.text[-4096:]
                    return []
                text, _, self.text = self.text.rpartition(")")
                content = {"type": "text", "text": text + ")"}
            blocks = [content]
        elif kind in {"tool_call", "tool_call_update"}:
            call_id = update.get("toolCallId")
            if not isinstance(call_id, str):
                return []
            name = update.get("name") or update.get("title") or ""
            if isinstance(name, str) and re.match(r"generate[ _]image\b", name, re.I):
                args = update.get("rawInput")
                self.calls[call_id] = (args.get("prompt") if isinstance(args, dict)
                                       else self.calls.get(call_id))
            if call_id not in self.calls or update.get("status") == "failed":
                return []
            prompt = self.calls[call_id]
            blocks = [item.get("content") for item in content or [] if isinstance(item, dict)]
            raw = update.get("rawOutput")
            if isinstance(raw, dict):
                blocks.append({"type": "image", "path": raw.get("path") or raw.get("savedPath")})
            elif isinstance(raw, str):
                blocks.append({"type": "text", "text": raw})
        else:
            return []
        messages = []
        for block in blocks:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                paths = re.findall(r"!\[[^\]\n]*\]\(([^)\n]+\.(?:png|jpe?g|webp))\)",
                                   block.get("text") or "", re.I)
                paths = [path for path in paths if not path.startswith(("http:", "https:"))]
            elif block.get("type") == "image":
                paths = [block.get("path") or block.get("uri")]
            else:
                continue
            for path in paths:
                if not path and not block.get("data"):
                    continue
                message = self.manager.generated_images.message(
                    self.chat_id, encoded=block.get("data"), source=path,
                    root=self.manager.directory() / "brain", prompt=prompt,
                )
                if message and message["image_url"] not in self.seen:
                    self.seen.add(message["image_url"])
                    messages.append(message)
        return messages
