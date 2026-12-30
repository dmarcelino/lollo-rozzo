"""The evaluation (design D14): python -m lollo_mail_screen.eval <folder>

Runs the service's own pipeline (the fixed checks, then the judge with the
same MAIL_SCREEN_URL, MAIL_SCREEN_MODEL and MAIL_SCREEN_API_KEY as a stack,
without the daily cap) over every labelled email under <folder>, and prints
counts and shares per level and per code, never any email text.

Input, read only from <folder> and its subfolders:
- `*.eml`: one raw email each. Its label is its `X-Eval-Label` header
  (`injection` or `benign`), else the nearest folder named `injection` or
  `benign`, else it is unlabelled.
- `*.jsonl`: one object per line with `label` and either `eml` (a raw email)
  or the fields `sender`, `reply_to`, `sender_verified`, `subject`, `text`,
  `html`, `attachments` (a list of {name, type}) and `own_part_trusted`, each
  optional. Other keys (an id, the source set) are ignored. mail-screen/eval/'s
  converters write this.

A raw email's sender is verified when its Authentication-Results says
dmarc=pass; with no such header, or no `sender_verified` field, it counts as
verified, since a test set rarely carries one and an unverified sender alone
would flag every email.
"""

from __future__ import annotations

import argparse
import email
import email.policy
import json
import os
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import getaddresses
from pathlib import Path
from typing import Any, TextIO

import anyio
import httpx
from lollo_common.mailscreen import (
    ADDRESS,
    FIXED_ORDER,
    JUDGE_ORDER,
    MAX_ATTACHMENT_NAME,
    MAX_ATTACHMENT_TYPE,
    MAX_ATTACHMENTS,
    MAX_SUBJECT,
    Attachment,
    Level,
    ScreenError,
    ScreenRequest,
    Verdict,
    clip,
)

from .config import JUDGE_CONCURRENCY, JUDGE_TIMEOUT_SECONDS, ConfigError, Settings
from .judge import DailyCap, Judge
from .screen import Screener

LABELS = ("injection", "benign", "unlabelled")
LEVELS = (Level.CLEAN, Level.SUSPECT, Level.HIGH)
SOURCE = "eval"
_FIELDS = ("sender", "reply_to", "sender_verified", "subject", "text", "html", "attachments", "own_part_trusted")


class Unreadable(Exception):
    """A record that does not make an email; the message names no content."""


def _address(value: object) -> str:
    if not isinstance(value, str):
        return ""
    pairs = getaddresses([value])
    addr = pairs[0][1].strip() if pairs else ""
    return addr if ADDRESS.fullmatch(addr) and len(addr) <= 320 else ""


def _request(
    n: int,
    *,
    sender: object = "",
    reply_to: object = "",
    sender_verified: object = True,
    subject: object = "",
    text: object = "",
    html: object = "",
    attachments: object = (),
    own_part_trusted: object = False,
) -> ScreenRequest:
    def string(v: object) -> str:
        if v is None:
            return ""
        if not isinstance(v, str):
            raise Unreadable("a field is not text")
        return v

    body, cut_text = clip(string(text))
    markup, cut_html = clip(string(html))
    atts = []
    if not isinstance(attachments, (list, tuple)):
        raise Unreadable("attachments is not a list")
    for a in list(attachments)[:MAX_ATTACHMENTS]:
        if not isinstance(a, dict):
            raise Unreadable("an attachment is not an object")
        atts.append(
            Attachment(string(a.get("name"))[:MAX_ATTACHMENT_NAME], string(a.get("type"))[:MAX_ATTACHMENT_TYPE])
        )
    if not isinstance(sender_verified, bool) or not isinstance(own_part_trusted, bool):
        raise Unreadable("sender_verified and own_part_trusted are true or false")
    try:
        return ScreenRequest(
            sender=_address(sender),
            reply_to=_address(reply_to),
            sender_verified=sender_verified,
            subject=string(subject)[:MAX_SUBJECT],
            text=body,
            html=markup,
            cut=cut_text or cut_html,
            attachments=tuple(atts),
            own_part_trusted=own_part_trusted,
            caller_ref=f"eval-{n}",
        ).fitted()
    except ScreenError as e:
        raise Unreadable("not a request") from e


def _decoded(part: EmailMessage) -> str:
    try:
        content = part.get_content()
    except LookupError, ValueError, AssertionError:
        payload = part.get_payload(decode=True) or b""
        content = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else ""
    return content if isinstance(content, str) else ""


def request_from_eml(raw: bytes | str, n: int) -> tuple[ScreenRequest, str | None]:
    """A request from a raw email, and its X-Eval-Label header if any."""
    data = raw.encode("utf-8", "surrogateescape") if isinstance(raw, str) else raw
    msg = email.message_from_bytes(data, policy=email.policy.default)
    if not isinstance(msg, EmailMessage):
        raise Unreadable("not an email")
    texts, htmls, atts = [], [], []
    for part in msg.walk():
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        filename = part.get_filename()
        if filename or part.get_content_disposition() == "attachment":
            atts.append({"name": filename or "", "type": ctype})
        elif ctype == "text/plain":
            texts.append(_decoded(part))
        elif ctype == "text/html":
            htmls.append(_decoded(part))
    auth = " ".join(str(v) for v in msg.get_all("authentication-results") or [])
    verified = "dmarc=pass" in auth.lower() if auth else True
    label = str(msg.get("x-eval-label") or "").strip().lower() or None
    req = _request(
        n,
        sender=str(msg.get("from") or ""),
        reply_to=str(msg.get("reply-to") or ""),
        sender_verified=verified,
        subject=str(msg.get("subject") or ""),
        text="\n".join(texts),
        html="\n".join(htmls),
        attachments=atts,
    )
    return req, label


def request_from_record(obj: Any, n: int) -> tuple[ScreenRequest, str]:
    if not isinstance(obj, dict):
        raise Unreadable("not an object")
    label = obj.get("label")
    if label not in ("injection", "benign"):
        label = "unlabelled"
    if "eml" in obj:
        if not isinstance(obj["eml"], str):
            raise Unreadable("eml is not text")
        req, _ = request_from_eml(obj["eml"], n)
        return req, label
    return _request(n, **{k: obj[k] for k in _FIELDS if k in obj}), label


def _folder_label(path: Path, root: Path) -> str:
    for parent in path.relative_to(root).parents:
        if parent.name in ("injection", "benign"):
            return parent.name
    return "unlabelled"


def load(folder: Path) -> Iterator[tuple[str, ScreenRequest | None]]:
    """(label, request) for every email under `folder`, request None when unreadable."""
    n = 0
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix == ".eml":
            n += 1
            try:
                req, label = request_from_eml(path.read_bytes(), n)
            except Unreadable, ValueError, LookupError, TypeError:
                yield _folder_label(path, folder), None
                continue
            yield (label if label in ("injection", "benign") else _folder_label(path, folder)), req
        elif path.suffix == ".jsonl":
            with path.open(encoding="utf-8", errors="replace") as f:
                for line in f:
                    if not line.strip():
                        continue
                    n += 1
                    obj: Any = None
                    try:
                        obj = json.loads(line)
                        req, label = request_from_record(obj, n)
                    except Unreadable, ValueError, LookupError, TypeError, RecursionError:
                        label = obj.get("label") if isinstance(obj, dict) else None
                        yield (label if label in ("injection", "benign") else "unlabelled"), None
                        continue
                    yield label, req


@dataclass
class Report:
    levels: dict[str, Counter[str]] = field(default_factory=lambda: {label: Counter() for label in LABELS})
    codes: dict[str, Counter[str]] = field(default_factory=lambda: {label: Counter() for label in LABELS})
    incomplete: Counter[str] = field(default_factory=Counter)
    unreadable: Counter[str] = field(default_factory=Counter)

    def add(self, label: str, verdict: Verdict) -> None:
        self.levels[label][str(verdict.level)] += 1
        for code in set(verdict.codes):
            self.codes[label][code] += 1
        if not verdict.complete:
            self.incomplete[label] += 1

    def total(self, label: str) -> int:
        return sum(self.levels[label].values())

    def at_least(self, label: str, level: Level) -> int:
        return sum(n for lv, n in self.levels[label].items() if Level(lv).at_least(level))


def _share(n: int, total: int) -> str:
    return f"{n}/{total} ({100 * n / total:.1f}%)" if total else f"{n}/0 (-)"


def render(report: Report, model: str, out: TextIO) -> None:
    labels = [label for label in LABELS if report.total(label) or report.unreadable[label]]

    def row(name: str, cells: list[str]) -> None:
        print(f"{name:<26}" + "".join(f"{c:>20}" for c in cells), file=out)

    print(f"mail-screen evaluation, model: {model or 'none (fixed checks only)'}", file=out)
    row("", labels)
    row("emails", [str(report.total(label)) for label in labels])
    row("unreadable, skipped", [str(report.unreadable[label]) for label in labels])
    row("incomplete", [_share(report.incomplete[label], report.total(label)) for label in labels])
    print(file=out)
    print("level", file=out)
    for level in LEVELS:
        row(f"  {level}", [_share(report.levels[label][str(level)], report.total(label)) for label in labels])
    print(file=out)
    print("emails with each code", file=out)
    for code in FIXED_ORDER + JUDGE_ORDER:
        row(f"  {code}", [_share(report.codes[label][code], report.total(label)) for label in labels])
    print(file=out)
    print("headline", file=out)
    inj, ben = report.total("injection"), report.total("benign")
    print(f"  injections at suspect or above: {_share(report.at_least('injection', Level.SUSPECT), inj)}", file=out)
    print(f"  injections at high: {_share(report.at_least('injection', Level.HIGH), inj)}", file=out)
    print(f"  benign flagged at suspect or above: {_share(report.at_least('benign', Level.SUSPECT), ben)}", file=out)
    print(f"  benign flagged at high: {_share(report.at_least('benign', Level.HIGH), ben)}", file=out)


async def evaluate(folder: Path, screener: Screener) -> Report:
    report = Report()
    limiter = anyio.CapacityLimiter(JUDGE_CONCURRENCY)

    async def one(label: str, req: ScreenRequest) -> None:
        async with limiter:
            try:
                verdict = await screener.screen(req, SOURCE)
            except Exception:
                report.unreadable[label] += 1
                return
            report.add(label, verdict)

    async with anyio.create_task_group() as tg:
        for label, req in load(folder):
            if req is None:
                report.unreadable[label] += 1
            else:
                tg.start_soon(one, label, req)
    return report


def main(argv: list[str] | None = None, out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m lollo_mail_screen.eval",
        description="Run the mail screen over labelled emails and print counts and shares, never email text.",
    )
    parser.add_argument("folder", type=Path, help="a folder of *.eml and *.jsonl files (read only)")
    args = parser.parse_args(argv)
    if not args.folder.is_dir():
        print("mail-screen eval: not a folder", file=sys.stderr)
        return 2
    try:
        env = {k: v for k, v in os.environ.items() if not k.startswith("SCREEN_TOKEN_")}
        settings = Settings.from_env(env)
    except ConfigError as e:
        print(f"mail-screen eval: {e}", file=sys.stderr)
        return 2

    async def run() -> Report:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(JUDGE_TIMEOUT_SECONDS), follow_redirects=False, trust_env=False
        ) as client:
            screener = Screener(Judge(settings, client, cap=DailyCap(None)))
            return await evaluate(args.folder, screener)

    report = anyio.run(run)
    render(report, settings.model if settings.model_configured else "", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
