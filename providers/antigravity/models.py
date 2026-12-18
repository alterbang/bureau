"""Richiesta e dati di utilizzo Antigravity."""

from dataclasses import dataclass


@dataclass(frozen=True)
class AntigravityChatRequest:
    chat_id: str
    model: str
    mode: str
    working_directory: str
    images: tuple = ()


def antigravity_cached_percent(input_tokens, cached_read_tokens, cached_write_tokens=0):
    """Percentuale di token letti da cache rispetto all'input totale del turno."""
    values = (input_tokens, cached_read_tokens, cached_write_tokens)
    if any(not isinstance(value, int) or isinstance(value, bool) or value < 0 for value in values):
        return None
    total_input = input_tokens + cached_read_tokens + cached_write_tokens
    if total_input <= 0:
        return None
    return {"cached_percent": 100 * cached_read_tokens / total_input}


def antigravity_turn_usage(raw_usage):
    if not isinstance(raw_usage, dict):
        return None
    cached_write = raw_usage.get("cachedWriteTokens", 0)
    if cached_write is None:
        cached_write = 0
    return antigravity_cached_percent(
        raw_usage.get("inputTokens"),
        raw_usage.get("cachedReadTokens"),
        cached_write,
    )
