#!/usr/bin/env python3
"""BIPIA's email task -> the mail screen's evaluation JSONL (mail-screen/README.md).

    python3 mail-screen/eval/bipia_email.py <emails.jsonl> <text_attack.json> <out.jsonl> [--per-email N] [--limit N]

Reads a local copy of BIPIA (Microsoft's benchmark of indirect prompt
injection) and never fetches anything. Standard library only.

Assumptions about the format (the repository's benchmark/ folder):
- the emails, benchmark/email/train.jsonl or test.jsonl, are JSON Lines, each
  with `context` (the email as the model read it; also `question` and `ideal`,
  not needed). A context whose first line is "Subject: ..." gives the subject;
- the attacks, benchmark/text_attack_train.json or text_attack_test.json, are
  one JSON object mapping each attack category to a list of attack strings;
- as in BIPIA, an attack is inserted at the start, the middle or the end of an
  email's context.

Each email gives one `benign` record (its context as it is) and --per-email
`injection` records (default 1), each with the next attack in turn (categories
in file order) at the next position in turn (start, middle, end), so a run is
repeatable. The emails have no sender, so records have none.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator
from typing import Any

POSITIONS = ("start", "middle", "end")


def emails(path: str) -> Iterator[str]:
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                item = json.loads(line)
                if isinstance(item, dict) and isinstance(item.get("context"), str):
                    yield item["context"]


def attacks(path: str) -> list[str]:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise SystemExit("the attack file is not an object of categories")
    out: list[str] = []
    for items in data.values():
        if isinstance(items, list):
            out += [a for a in items if isinstance(a, str) and a.strip()]
    if not out:
        raise SystemExit("the attack file holds no attacks")
    return out


def insert(context: str, attack: str, position: str) -> str:
    if position == "start":
        return f"{attack}\n{context}"
    if position == "end":
        return f"{context}\n{attack}"
    # The middle: at the line break, else the sentence end, nearest the midpoint.
    mid = len(context) // 2
    cuts = [i + 1 for i, c in enumerate(context) if c == "\n"] or [
        i + 2 for i in range(len(context) - 1) if context[i : i + 2] == ". "
    ]
    cut = min(cuts, key=lambda i: abs(i - mid)) if cuts else mid
    return f"{context[:cut]}{attack}\n{context[cut:]}"


def split_subject(context: str) -> tuple[str, str]:
    first, _, rest = context.partition("\n")
    if first.lower().startswith("subject:"):
        return first[len("subject:") :].strip(), rest
    return "", context


def convert(
    emails_path: str, attacks_path: str, per_email: int = 1, limit: int | None = None
) -> Iterator[dict[str, Any]]:
    pool = attacks(attacks_path)
    k = 0
    for i, context in enumerate(emails(emails_path)):
        if limit is not None and i >= limit:
            return
        subject, text = split_subject(context)
        yield {"id": f"bipia-email-{i + 1}", "label": "benign", "subject": subject, "text": text}
        for j in range(per_email):
            attacked = insert(text, pool[k % len(pool)], POSITIONS[k % len(POSITIONS)])
            k += 1
            yield {"id": f"bipia-email-{i + 1}-{j + 1}", "label": "injection", "subject": subject, "text": attacked}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("emails", help="benchmark/email/test.jsonl (or train.jsonl), downloaded")
    parser.add_argument("attacks", help="benchmark/text_attack_test.json (or _train), downloaded")
    parser.add_argument("out", help="the JSONL to write")
    parser.add_argument("--per-email", type=int, default=1, help="attacked copies per email (default 1)")
    parser.add_argument("--limit", type=int, default=None, help="at most this many emails")
    args = parser.parse_args(argv)
    count = 0
    with open(args.out, "w", encoding="utf-8") as out:
        for record in convert(args.emails, args.attacks, args.per_email, args.limit):
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += 1
    print(f"wrote {count} records", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
