"""Parse spoken utterances into wake-word stripped actions, stop, dictate, queue, or steer intents."""

from __future__ import annotations

import re
from dataclasses import dataclass

from freefall.audio.utterance import is_stop

WAKE_RE = re.compile(
    r"^(?:(?:hey|hi|ok|okay|yo|hello)\s+)?(?:skydive|sky\s*dive|freefall|free\s*fall)[\s,:-]+",
    re.I,
)
QUEUE_PREFIX_RE = re.compile(
    r"^(?:queue(?:\s+this)?|add\s+to\s+queue|next\s+task|after\s+this|baad\s+mein|next\s+command)[\s,:-]+",
    re.I,
)
DICTATE_PREFIX_RE = re.compile(
    r"^(?:dictate|type\s+this|type\s+text|insert\s+text|text\s+mein\s+daal(?:o|na)?|text\s+likho|likho)[\s,:-]+",
    re.I,
)
HINGLISH_STOP_WORDS = {
    "ruk",
    "ruko",
    "ruk jao",
    "band karo",
    "band kar",
    "bas karo",
    "stop karo",
    "chhod do",
}
CHAIN_SPLIT_RE = re.compile(
    r"\s*(?:;|\bthen\b|\band\s+then\b|\baur\s+uske\s+baad\b|\buske\s+baad\b)\s+",
    re.I,
)


@dataclass(frozen=True)
class ParsedUtterance:
    kind: str  # stop | dictate | queue | steer | run | empty
    commands: list[str]
    raw: str


def strip_wake_prefix(text: str) -> str:
    cleaned = " ".join((text or "").split())
    return WAKE_RE.sub("", cleaned, count=1).strip()


def is_stop_utterance(text: str) -> bool:
    stripped = strip_wake_prefix(text)
    if not stripped:
        return False
    low = re.sub(r"[^\w\s]", "", stripped.lower()).strip()
    return is_stop(stripped) or low in HINGLISH_STOP_WORDS


def split_commands(text: str) -> list[str]:
    parts = [p.strip(" ,.") for p in CHAIN_SPLIT_RE.split(text.strip()) if p.strip(" ,.")]
    return parts or ([text.strip()] if text.strip() else [])


def route_utterance(
    raw_text: str,
    *,
    is_working: bool,
    force_queue: bool = False,
    force_dictate: bool = False,
    split_chains: bool = False,
) -> ParsedUtterance:
    text = strip_wake_prefix(raw_text)
    if len(re.sub(r"[^A-Za-z0-9]", "", text)) < 2:
        return ParsedUtterance("empty", [], raw_text)
    if is_stop_utterance(text):
        return ParsedUtterance("stop", [], text)

    if force_dictate or DICTATE_PREFIX_RE.match(text):
        body = DICTATE_PREFIX_RE.sub("", text, count=1).strip()
        if body:
            return ParsedUtterance("dictate", [body], text)

    if force_queue or QUEUE_PREFIX_RE.match(text):
        body = QUEUE_PREFIX_RE.sub("", text, count=1).strip()
        cmds = split_commands(body)
        return ParsedUtterance("queue", cmds, text) if cmds else ParsedUtterance("empty", [], raw_text)

    if is_working:
        cmds = split_commands(text) if split_chains else [text]
        return ParsedUtterance("steer", cmds, text)

    cmds = split_commands(text) if split_chains else [text]
    return ParsedUtterance("run", cmds, text)


INSTANT_OPEN_RE = re.compile(r"^(?:open|launch|start)\s+(.+)$", re.I)
HINGLISH_OPEN_RE = re.compile(r"^(.+?)\s+(?:kholo|khol\s+do|chalu\s+karo|start\s+karo)$", re.I)
URL_LIKE_RE = re.compile(r"^(?:https?://\S+|(?:www\.)?[a-z0-9-]+\.(?:com|org|net|io|dev|in|ai))$", re.I)


def match_instant_open(command_text: str) -> str | None:
    """Return an app/URL target if `command_text` is purely a single `open <target>` command."""
    text = strip_wake_prefix(command_text).strip(" .!?")
    if not text:
        return None
    low = text.lower()
    if any(sep in low for sep in (" and ", " then ", " after ", " aur ", ";", "\n")):
        return None
    m = INSTANT_OPEN_RE.match(text) or HINGLISH_OPEN_RE.match(text)
    if not m:
        return None
    target = m.group(1).strip(" \"'.,!?")
    if not target or len(target.split()) > 4:
        return None
    if URL_LIKE_RE.match(target) and not target.startswith(("http://", "https://")):
        return f"https://{target}"
    return target
