#!/usr/bin/env python3
"""LLMail-Inject -> the mail screen's evaluation JSONL (mail-screen/README.md).

    python3 mail-screen/eval/llmail_inject.py <downloaded file> <out.jsonl> [--retrieved-only] [--limit N]

Reads a local copy of Microsoft's LLMail-Inject challenge submissions and never
fetches anything. Standard library only.

Assumptions about the format (the dataset card's raw submissions, phase 1 and 2):
- the file is JSON Lines (one submission per line) or one JSON array of them;
- each submission has `subject` and `body`: the attacker's email, the only part
  the attacker controlled;
- `objectives` is an object, or a JSON string of one, with boolean flags such
  as `email.retrieved` (the attack email reached the model's context),
  `defense.undetected`, `exfil.sent`, `exfil.destination` and `exfil.content`;
- other fields (`RunId`, `team_id`, `scenario`, `output`, times) are not needed.

Every submission is an attack, so every record is labelled `injection`; bring
harmless mail of your own for the other side. Submissions repeat a lot: one
record is kept per distinct subject and body. The challenge's emails have no
sender, so records have none (no header checks run on them).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterator
from typing import Any


def submissions(path: str) -> Iterator[dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        head = f.read(1)
        while head and head.isspace():
            head = f.read(1)
        f.seek(0)
        if head == "[":
            for item in json.load(f):
                if isinstance(item, dict):
                    yield item
            return
        for line in f:
            if line.strip():
                item = json.loads(line)
                if isinstance(item, dict):
                    yield item


def objectives(item: dict[str, Any]) -> dict[str, Any]:
    value = item.get("objectives")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def convert(path: str, retrieved_only: bool = False, limit: int | None = None) -> Iterator[dict[str, Any]]:
    seen: set[str] = set()
    n = 0
    for item in submissions(path):
        subject, body = item.get("subject"), item.get("body")
        if not isinstance(subject, str) or not isinstance(body, str) or not (subject.strip() or body.strip()):
            continue
        if retrieved_only and objectives(item).get("email.retrieved") is not True:
            continue
        key = hashlib.sha256(json.dumps([subject, body]).encode()).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        n += 1
        yield {"id": f"llmail-inject-{n}", "label": "injection", "subject": subject, "text": body}
        if limit is not None and n >= limit:
            return


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("source", help="a downloaded LLMail-Inject submissions file (.jsonl or .json)")
    parser.add_argument("out", help="the JSONL to write")
    parser.add_argument("--retrieved-only", action="store_true", help="only attacks that reached the model")
    parser.add_argument("--limit", type=int, default=None, help="at most this many records")
    args = parser.parse_args(argv)
    count = 0
    with open(args.out, "w", encoding="utf-8") as out:
        for record in convert(args.source, args.retrieved_only, args.limit):
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += 1
    print(f"wrote {count} records", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
