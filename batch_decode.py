"""Read archived Batch response envelopes without parsing partial model output."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Any

MAX_LINE = 8 * 1024 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate object key.")
        result[key] = value
    return result


def _finite(value):
    """Keep decimal multiples exact and canonicalize integral decimal literals."""
    if len(value) > 1024:
        raise ValueError("Numeric literal too long.")
    try:
        decimal = Decimal(value)
    except InvalidOperation:
        raise ValueError("Invalid number.") from None
    if not decimal.is_finite() or abs(decimal.adjusted()) > 308:
        raise ValueError("Number outside replay bounds.")
    number = Fraction(decimal)
    return number.numerator if number.denominator == 1 else number


def _integer(value):
    if len(value) > 1024:
        raise ValueError("Numeric literal too long.")
    return int(value)


def load_json(text: str):
    return json.loads(
        text,
        object_pairs_hook=_unique,
        parse_constant=_finite,
        parse_float=_finite,
        parse_int=_integer,
    )


@dataclass(frozen=True)
class Record:
    """Internal only. Never include value or custom_id in a diagnostic."""

    line: int
    status: str
    custom_id: str | None = field(default=None, repr=False)
    value: Any = field(default=None, repr=False)


def _chat(body: dict) -> tuple[str, str | None]:
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return "missing_output", None
    if len(choices) != 1:
        return "multiple_choices", None
    choice = choices[0]
    if not isinstance(choice, dict):
        return "invalid_envelope", None
    reason = choice.get("finish_reason")
    if reason != "stop":
        if reason == "length":
            return "truncated", None
        if reason == "content_filter":
            return "filtered", None
        if reason in ("tool_calls", "function_call"):
            return "tool_call", None
        return "incomplete", None
    message = choice.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return "invalid_envelope", None
    if message.get("refusal") is not None:
        return "refusal", None
    if message.get("tool_calls") or message.get("function_call"):
        return "tool_call", None
    return "candidate", message.get("content")


def _responses(body: dict) -> tuple[str, str | None]:
    status = body.get("status")
    if status != "completed":
        if status == "incomplete":
            details = body.get("incomplete_details")
            reason = details.get("reason") if isinstance(details, dict) else None
            if reason == "max_output_tokens":
                return "truncated", None
            if reason == "content_filter":
                return "filtered", None
            return "incomplete", None
        return (
            "response_failed" if status in ("failed", "cancelled") else "not_completed"
        ), None
    output = body.get("output")
    if not isinstance(output, list) or not output:
        return "missing_output", None
    messages = []
    has_tool = False
    for item in output:
        if not isinstance(item, dict):
            return "invalid_envelope", None
        if item.get("type") == "message":
            messages.append(item)
        elif isinstance(item.get("type"), str) and item["type"].endswith("_call"):
            has_tool = True
        elif not isinstance(item.get("type"), str):
            return "invalid_envelope", None
    if not messages:
        return ("tool_call" if has_tool else "missing_output"), None
    if any(m.get("status", "completed") != "completed" for m in messages):
        return "incomplete", None
    if any(m.get("role") != "assistant" for m in messages):
        return "invalid_envelope", None
    pieces = []
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list) or not all(isinstance(p, dict) for p in content):
            return "invalid_envelope", None
        pieces.extend(content)
    if any(p.get("type") == "refusal" for p in pieces):
        return "refusal", None
    if len(messages) > 1 or len(pieces) > 1:
        return "ambiguous_output", None
    if not pieces or pieces[0].get("type") != "output_text":
        return "missing_output", None
    return "candidate", pieces[0].get("text")


def decode(line: int, raw: bytes) -> Record:
    """Return one mutually exclusive status for a non-blank physical input line."""
    if len(raw) > MAX_LINE:
        raise ValueError(f"Record at line {line} exceeds 8 MiB.")
    try:
        row = load_json(raw.decode("utf-8-sig" if line == 1 else "utf-8"))
    except (ValueError, RecursionError):
        return Record(line, "invalid_line")
    if not isinstance(row, dict):
        return Record(line, "invalid_envelope")
    key = row.get("custom_id")
    if not isinstance(key, str) or not key.strip():
        return Record(line, "missing_id")
    if len(key) > 1024:
        return Record(line, "invalid_id")
    if row.get("error") is not None:
        return Record(line, "batch_error", key)
    response = row.get("response")
    if not isinstance(response, dict) or type(response.get("status_code")) is not int:
        return Record(line, "invalid_envelope", key)
    if not 200 <= response["status_code"] < 300:
        return Record(line, "http_error", key)
    body = response.get("body")
    if not isinstance(body, dict):
        return Record(line, "invalid_envelope", key)
    if body.get("error") is not None:
        return Record(line, "response_failed", key)
    if body.get("object") == "response":
        status, text = _responses(body)
    elif body.get("object") == "chat.completion":
        status, text = _chat(body)
    else:
        return Record(line, "unsupported", key)
    if status != "candidate":
        return Record(line, status, key)
    if not isinstance(text, str) or not text.strip():
        return Record(line, "missing_output", key)
    try:
        value = load_json(text)
    except (ValueError, RecursionError):
        return Record(line, "invalid_json", key)
    return Record(line, "ready", key, value)
