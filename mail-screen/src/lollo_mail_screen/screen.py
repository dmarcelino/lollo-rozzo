"""One email in, a verdict out: the fixed checks, the judge, and the level rules
of lollo_common.mailscreen (verdict_for, level_for), which this service never
redefines."""

from __future__ import annotations

import anyio
from lollo_common.mailscreen import Finding, ScreenRequest, Status, Verdict, verdict_for
from lollo_common.mailtext import Analysis, analyse

from .checks import fixed_findings
from .judge import Judge


class Screener:
    def __init__(self, judge: Judge):
        self.judge = judge

    @property
    def model(self) -> str:
        return self.judge.settings.model if self.judge.configured else ""

    def status(self) -> Status:
        return Status(self.judge.configured, self.judge.last_answer)

    async def screen(self, req: ScreenRequest, source: str) -> Verdict:
        # Off the event loop: a large, deeply nested body takes a moment.
        analysis, fixed = await anyio.to_thread.run_sync(_fixed, req)
        mismatch = any(f.code == "plain_html_mismatch" for f in fixed)
        judged = await self.judge.judge(source, req, analysis, mismatch)
        return verdict_for(fixed, judged, req.own_part_trusted, self.model)


def _fixed(req: ScreenRequest) -> tuple[Analysis, tuple[Finding, ...]]:
    analysis = analyse(req.subject, req.text, req.html)
    return analysis, fixed_findings(req, analysis)
