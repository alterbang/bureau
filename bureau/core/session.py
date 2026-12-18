"""Shared helpers for native sessions."""

import re

from process_support import process_exists


def session_is_running(session_dir):
    for marker in session_dir.glob("inuse.*.lock"):
        match = re.fullmatch(r"inuse\.(\d+)\.lock", marker.name)
        if match and process_exists(int(match.group(1))):
            return True
    return False
