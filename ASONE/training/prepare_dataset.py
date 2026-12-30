"""Merge seed examples and live ASONE interaction logs into an SFT JSONL dataset."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _normalize_message(msg: dict[str, Any]) -> dict[str, str] | None:
    role = msg.get("role", "")
    content = (msg.get("content") or "").strip()
    tool_calls = msg.get("tool_calls") or []

    if role == "assistant" and tool_calls:
        calls_text = "\n".join(
            f"<tool_call>\n{json.dumps(tc.get('function', tc), ensure_ascii=False)}\n</tool_call>"
            for tc in tool_calls
        )
        combined = f"{content}\n{calls_text}".strip() if content else calls_text
        return {"role": "assistant", "content": combined}

    if role == "tool":
        return {"role": "user", "content": f"<tool_response>\n{content}\n</tool_response>"}

    if role in {"system", "user", "assistant"} and content:
        return {"role": role, "content": content}
    return None


def build_dataset(seed_path: Path, logs_path: Path, output_path: Path) -> int:
    """Combine valid chat + tool-calling episodes into `output_path` and return count."""
    records: list[dict] = []
    for src in (seed_path, logs_path):
        if not src.exists():
            continue
        with src.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                messages = obj.get("messages")
                if not isinstance(messages, list):
                    continue
                cleaned = [norm for m in messages if (norm := _normalize_message(m)) is not None]
                if len(cleaned) >= 2:
                    records.append({"messages": cleaned})

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as out:
        for rec in records:
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return len(records)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Prepare ASONE QLoRA training dataset.")
    parser.add_argument("--seed", type=Path, default=root / "training" / "seed_examples.jsonl")
    parser.add_argument("--logs", type=Path, default=root / "data" / "training_logs.jsonl")
    parser.add_argument("--out", type=Path, default=root / "data" / "asone_sft_dataset.jsonl")
    args = parser.parse_args()

    count = build_dataset(args.seed, args.logs, args.out)
    print(f"Prepared {count} training conversations -> {args.out}")


if __name__ == "__main__":
    main()
