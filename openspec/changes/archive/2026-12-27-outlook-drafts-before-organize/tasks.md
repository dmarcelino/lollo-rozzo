# Tasks

## 1. The order

- [x] 1.1 In `outlook/src/lollo_outlook/levels.py`, make mail's order `readonly`, `drafts`, `organize`, `send`, `full`, and note in the module's docstring that mail departs from Lettuce's Gmail order on purpose (drafts are visible; organize can move mail out of sight). Verify with `outlook/tests/test_levels.py`, updated: the ranks, `send` permitting all four lower levels, `drafts` not permitting `organize`, `organize` permitting `drafts`.
- [x] 1.2 Add tool-level tests in `outlook/tests/test_enforcement.py` for the spec's scenarios:
  - at `drafts`, a reply draft is written and `move_message`, `mark_read`, `set_flag` and `set_categories` are refused with an answer naming `organize`;
  - at `organize`, a forward draft and a flag both run, and `send_draft` is refused with an answer naming `send`;
  - at `send`, a read, a draft and a move all run.

  Verify they pass with `tests/run-sidecar.sh outlook`.
- [x] 1.3 Add a test in `outlook/tests/test_page.py` that the page lists off, readonly, drafts, organize, send, full in that order. Verify with `tests/run-sidecar.sh outlook`.

## 2. Docs

- [x] 2.1 Update the mail row of `docs/outlook.md`'s levels table to the new order, with what each level adds. Say there that `full` allows nothing more than `send` today, not "mailbox settings". Verify with `node scripts/check-doc-links.mjs` and a read of the table against the spec.
- [x] 2.2 Update `outlook/DESIGN.md`'s permission model table to the new order. Send is "send a draft", and `full` adds nothing today. Verify by reading it against `mcp_tools.py`'s `require("mail", ...)` calls.
- [x] 2.3 Update the levels note in `docs/diagrams/outlook-flow.json` to the new order. Verify it still validates with archify's `validate`; its HTML and SVG are rebuilt with `outlook-rest-streamed-signin`'s open diagram tasks.

## 3. Checks

- [x] 3.1 Run `tests/run-sidecar.sh outlook`, `node scripts/check-doc-links.mjs` and `openspec validate outlook-drafts-before-organize --strict`, and confirm all pass.
