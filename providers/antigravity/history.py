"""Metadati dei transcript nativi Antigravity."""

import json

from .models import antigravity_cached_percent


def attach_usage(chat_id, messages, *, directory, valid_session, normalize_timestamp, logger):
    """Timestamp, modello e quota cache del turno dal transcript nativo Antigravity."""
    if not valid_session(chat_id):
        return
    brain_root = (directory / "brain").resolve()
    transcript_path = (
        directory / "brain" / chat_id / ".system_generated" / "logs" / "transcript.jsonl"
    )
    if not transcript_path.is_file():
        return
    try:
        resolved = transcript_path.resolve()
        if not resolved.is_relative_to(brain_root):
            return
        lines = resolved.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        logger.warning("Transcript Antigravity non leggibile %s: %s", chat_id, exc)
        return
    turns = []
    for raw_line in lines:
        if not raw_line.strip():
            continue
        try:
            entry = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            logger.warning("Transcript Antigravity non valido %s: %s", chat_id, exc)
            return
        if not isinstance(entry, dict):
            continue
        kind = entry.get("type")
        if kind == "USER_INPUT":
            turns.append({
                "user_ts": normalize_timestamp(entry.get("created_at")) or None,
                "bot_ts": None,
                "model": None,
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "has_usage": False,
                "invalid_usage": False,
            })
        elif kind == "PLANNER_RESPONSE" and turns:
            turn = turns[-1]
            timestamp = normalize_timestamp(entry.get("created_at"))
            if timestamp:
                turn["bot_ts"] = timestamp
            model = entry.get("model")
            if isinstance(model, str) and model:
                turn["model"] = model
            input_tokens = entry.get("input_tokens")
            cached_tokens = entry.get("cache_read_tokens")
            if (isinstance(input_tokens, int) and not isinstance(input_tokens, bool)
                    and input_tokens >= 0
                    and isinstance(cached_tokens, int) and not isinstance(cached_tokens, bool)
                    and cached_tokens >= 0):
                turn["input_tokens"] += input_tokens
                turn["cache_read_tokens"] += cached_tokens
                turn["has_usage"] = True
            else:
                turn["invalid_usage"] = True
    user_indices = [index for index, message in enumerate(messages) if message["role"] == "user"]
    if not turns or len(turns) != len(user_indices):
        if turns and user_indices:
            logger.warning(
                "Turni transcript Antigravity non allineati (%s != %s): %s",
                len(turns), len(user_indices), chat_id,
            )
        return
    for turn_index, start in enumerate(user_indices):
        turn = turns[turn_index]
        end = user_indices[turn_index + 1] if turn_index + 1 < len(user_indices) else len(messages)
        if turn["user_ts"]:
            messages[start]["ts"] = turn["user_ts"]
        bot_messages = [message for message in messages[start:end] if message["role"] == "bot"]
        for bot in bot_messages:
            if turn["bot_ts"]:
                bot["ts"] = turn["bot_ts"]
            if turn["model"]:
                bot["model"] = turn["model"]
        if bot_messages and turn["has_usage"] and not turn["invalid_usage"]:
            usage = antigravity_cached_percent(
                turn["input_tokens"], turn["cache_read_tokens"],
            )
            if usage:
                bot_messages[-1]["usage"] = usage
