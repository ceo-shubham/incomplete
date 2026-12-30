"""Document parsing and line/sentence segmentation utilities."""

from __future__ import annotations

import io
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SUPPORTED_TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".srt",
    ".vtt",
    ".csv",
    ".json",
    ".docx",
    ".log",
}

_SRT_INDEX_RE = re.compile(r"^\d+$")
_TIMESTAMP_RE = re.compile(
    r"^\d{1,2}:\d{2}:\d{2}[.,]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[.,]\d{3}.*$"
)
_VTT_TIMESTAMP_RE = re.compile(
    r"^(?:\d{1,2}:)?\d{2}:\d{2}\.\d{3}\s*-->\s*(?:\d{1,2}:)?\d{2}:\d{2}\.\d{3}.*$"
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।\u0964\u0965])\s+")
_MD_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def _decode_bytes(raw_bytes: bytes) -> str:
    """Decode uploaded text bytes with sensible encoding fallbacks."""
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _parse_srt_or_vtt(text: str) -> str:
    """Extract spoken caption lines from SRT or WebVTT subtitles."""
    lines: list[str] = []
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.upper().startswith("WEBVTT") or stripped.startswith("NOTE"):
            continue
        if _SRT_INDEX_RE.match(stripped):
            continue
        if _TIMESTAMP_RE.match(stripped) or _VTT_TIMESTAMP_RE.match(stripped):
            continue
        cleaned = re.sub(r"<[^>]+>", "", stripped).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def _parse_markdown(text: str) -> str:
    """Normalize Markdown headings and inline links into clean spoken lines."""
    cleaned_lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("```"):
            continue
        stripped = _MD_HEADING_RE.sub("", stripped)
        stripped = _MD_LINK_RE.sub(r"\1", stripped)
        stripped = stripped.replace("**", "").replace("__", "").replace("`", "")
        stripped = re.sub(r"^\s*[-*+]\s+", "", stripped)
        if stripped:
            cleaned_lines.append(stripped)
    return "\n".join(cleaned_lines)


def _parse_docx(raw_bytes: bytes) -> str:
    """Extract non-empty paragraphs from a .docx archive using stdlib XML."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            xml_bytes = zf.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ValueError("Invalid .docx file: missing word/document.xml") from exc

    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for elem in root.iter():
        if elem.tag.endswith("}p"):
            chunks = [
                node.text
                for node in elem.iter()
                if node.tag.endswith("}t") and node.text
            ]
            para = "".join(chunks).strip()
            if para:
                paragraphs.append(para)
    return "\n".join(paragraphs)


def _parse_json_text(text: str) -> str:
    """Extract string values or JSON lines into readable lines."""
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return text

    collected: list[str] = []

    def _walk(node: Any) -> None:
        if isinstance(node, str):
            val = node.strip()
            if val:
                collected.append(val)
        elif isinstance(node, list):
            for item in node:
                _walk(item)
        elif isinstance(node, dict):
            for value in node.values():
                _walk(value)

    _walk(parsed)
    return "\n".join(collected) if collected else text


def parse_uploaded_document(filename: str, raw_bytes: bytes) -> str:
    """Parse an uploaded document into normalized multi-line plain text."""
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")

    ext = Path(filename or "upload.txt").suffix.lower()
    if ext == ".docx":
        text = _parse_docx(raw_bytes)
    elif ext in {".srt", ".vtt"}:
        text = _parse_srt_or_vtt(_decode_bytes(raw_bytes))
    elif ext in {".md", ".markdown"}:
        text = _parse_markdown(_decode_bytes(raw_bytes))
    elif ext == ".json":
        text = _parse_json_text(_decode_bytes(raw_bytes))
    elif ext in SUPPORTED_TEXT_EXTENSIONS or ext == "":
        text = _decode_bytes(raw_bytes)
    else:
        raise ValueError(
            f"Unsupported file type '{ext}'. Supported: "
            + ", ".join(sorted(SUPPORTED_TEXT_EXTENSIONS))
        )

    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        raise ValueError("No readable text content found in the uploaded file.")
    return normalized


def segment_text_into_lines(
    text: str, split_sentences: bool = False
) -> list[dict[str, Any]]:
    """Split text into numbered selectable lines for line-by-line TTS playback."""
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = [line.strip() for line in normalized.split("\n") if line.strip()]

    units: list[str] = []
    if split_sentences:
        for line in raw_lines:
            parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(line) if p.strip()]
            units.extend(parts or [line])
    else:
        units = raw_lines

    return [
        {
            "index": idx,
            "id": f"line-{idx}",
            "text": unit,
            "char_count": len(unit),
        }
        for idx, unit in enumerate(units, start=1)
    ]
