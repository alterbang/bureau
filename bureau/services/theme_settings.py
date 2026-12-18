"""Validation and persistence of theme preferences."""

import json
import re

from bureau.core.service_result import localized_message


class ThemeSettingsService:
    COLOR_IDS = (
        "obsidian", "emerald", "amber", "velvet", "nord", "paper",
        "dayglass", "sage",
    )
    BACKGROUND_STYLES = (
        "aurora", "alpine", "topo", "blueprint", "nebula", "solid", "custom",
    )
    ANIMATION_PROFILES = ("off", "soft", "vivid", "cinema")
    HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
    CUSTOM_BG_MAX_CHARS = 6_000_000
    DEFAULTS = {
        "color_theme": "obsidian",
        "custom_accent": None,
        "background_style": "aurora",
        "custom_background": None,
        "glass_blur": 18,
        "bg_opacity": 68,
        "animation_profile": "vivid",
        "hide_watermark": False,
        "watermark_opacity": 4,
    }

    @classmethod
    def validate_patch(cls, payload, base):
        if not isinstance(payload, dict):
            return None, localized_message("api.theme.invalidSettings")
        merged = dict(base)
        if "color_theme" in payload:
            val = payload["color_theme"]
            if not isinstance(val, str) or val not in cls.COLOR_IDS:
                return None, localized_message("api.theme.invalidColorTheme")
            merged["color_theme"] = val
        if "custom_accent" in payload:
            val = payload["custom_accent"]
            if val is not None and (
                not isinstance(val, str) or not cls.HEX_COLOR_RE.match(val)
            ):
                return None, localized_message("api.theme.invalidAccent")
            merged["custom_accent"] = val.lower() if isinstance(val, str) else None
        if "background_style" in payload:
            val = payload["background_style"]
            if not isinstance(val, str) or val not in cls.BACKGROUND_STYLES:
                return None, localized_message("api.theme.invalidBackground")
            merged["background_style"] = val
        if "custom_background" in payload:
            val = payload["custom_background"]
            if val is not None:
                if (
                    not isinstance(val, str)
                    or not val.lower().startswith("data:image/")
                    or len(val) > cls.CUSTOM_BG_MAX_CHARS
                ):
                    return None, localized_message("api.theme.invalidBackgroundImage")
            merged["custom_background"] = val
        if "glass_blur" in payload:
            val = payload["glass_blur"]
            if type(val) is not int or not (0 <= val <= 32):
                return None, localized_message("api.theme.invalidBlur")
            merged["glass_blur"] = val
        if "bg_opacity" in payload:
            val = payload["bg_opacity"]
            if type(val) is not int or not (0 <= val <= 100):
                return None, localized_message("api.theme.invalidOpacity")
            merged["bg_opacity"] = val
        if "animation_profile" in payload:
            val = payload["animation_profile"]
            if not isinstance(val, str) or val not in cls.ANIMATION_PROFILES:
                return None, localized_message("api.theme.invalidAnimation")
            merged["animation_profile"] = val
        if "hide_watermark" in payload:
            val = payload["hide_watermark"]
            if type(val) is not bool:
                return None, localized_message("api.theme.invalidSettings")
            merged["hide_watermark"] = val
        if "watermark_opacity" in payload:
            val = payload["watermark_opacity"]
            if type(val) is not int or not (1 <= val <= 10):
                return None, localized_message("api.theme.invalidWatermarkOpacity")
            merged["watermark_opacity"] = val
        if merged["background_style"] == "custom" and not merged["custom_background"]:
            merged["background_style"] = "aurora"
        return merged, None

    @classmethod
    def load(cls, db):
        row = db.execute(
            "SELECT value FROM bureau_settings WHERE key = 'theme_settings'"
        ).fetchone()
        if not row or not row["value"]:
            return dict(cls.DEFAULTS), None
        try:
            raw = json.loads(row["value"])
        except (TypeError, ValueError):
            return None, "impostazioni tema corrotte"
        return cls.validate_patch(raw, cls.DEFAULTS)

    @classmethod
    def save(cls, db, payload, current):
        updated, error = cls.validate_patch(payload, current)
        if error:
            return None, error
        db.execute(
            "INSERT INTO bureau_settings (key, value) VALUES ('theme_settings', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps(updated, separators=(",", ":")),),
        )
        db.commit()
        return updated, None
