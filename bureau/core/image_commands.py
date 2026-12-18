"""Image-generation commands carried by the normal chat turn."""

import json
import re
from contextlib import aclosing
from dataclasses import dataclass

from .service_result import localized_message


_COMMAND = re.compile(r"^/image(?=\s|$)", re.IGNORECASE)
_DETAILS = {
    "low": "a simple draft with essential shapes and minimal fine detail",
    "medium": "a balanced rendering with moderate detail and clean edges",
    "high": "a polished rendering with fine detail and carefully refined edges",
}
_INSTRUCTIONS = (
    "\n\n[Bureau /image]\n"
    "Use the provider's native image generation tool to create an image as the "
    "primary answer to the /image request above, even if it is phrased as a "
    "question. If no description is given, use the conversation context or "
    "choose a subject. Use attached images only if requested as references. "
    "Do not replace the image with prose, code, SVG, a search result or an "
    "external service. Add text only if useful."
)


@dataclass(frozen=True)
class ImageCommand:
    quality: str | None

    @classmethod
    def parse(cls, message):
        if not _COMMAND.match(message):
            return None
        parts = message.split(maxsplit=2)
        quality = parts[1].lower() if len(parts) > 1 else None
        return cls(quality if quality in _DETAILS else None)

    def prompt(self, message, *, native_quality):
        prompt = message + _INSTRUCTIONS
        if not self.quality:
            return prompt
        if native_quality:
            return f"{prompt} Set the tool's quality parameter to {self.quality}."
        return (
            f"{prompt} Treat '{self.quality}' after /image as a visual detail preference, "
            f"not part of the subject. Request {_DETAILS[self.quality]} in the image tool "
            "prompt, preserving the requested style. Leave native quality on its default."
        )

    async def require_image(self, events, chat_id, sse, *, native_quality):
        generated = False
        quality_matched = False
        async with aclosing(events):
            async for event in events:
                if event.startswith("data: "):
                    payload = json.loads(event.removeprefix("data: "))
                    kind = payload.get("type")
                    if kind == "tool.image":
                        generation = payload["image"].get("generation")
                        if isinstance(generation, dict):
                            generated = True
                            quality_matched |= generation.get("quality") == self.quality
                    if kind == "done" and (
                        not generated or (native_quality and self.quality and not quality_matched)
                    ):
                        yield sse({
                            "type": "error", "chat_id": chat_id,
                            "error": localized_message(
                                "chat.image.command.noImage" if not generated
                                else "chat.image.command.qualityMismatch",
                            ),
                            "_bureau_localize_error": True,
                        })
                        return
                yield event


def image_command_display(text):
    if _COMMAND.match(text):
        return text.partition(_INSTRUCTIONS)[0]
    return text
