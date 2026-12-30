# Tasks

## 1. Shared verdict shape and policy

- [x] 1.1 Add `lollo_common/mailscreen.py` (design D2, D3, D7). It holds:
  - the request and verdict shapes with validation: levels, the fixed code set with parts `own`/`quoted`/`forwarded`, size caps;
  - `action_for(verdict, trusted, can_write, spam_move)`;
  - the hold decision.

  Verify with new tests in the lollo-common suites:
  - every row of the spec's "action follows level and sender" table;
  - trusted mail never gives `quarantine`;
  - no write scope turns `quarantine` into a hold;
  - unknown codes and extra fields are refused.

  Run `tests/run-sidecar.sh gmail-triggers` and `tests/run-sidecar.sh notifications`: unchanged images still pass.
- [x] 1.2 Document the module in `lollo-common/README.md` (Files, "Who uses what") and its rule: a verdict carries codes, never email text. Verify that `node scripts/check-doc-links.mjs` passes.

## 2. The mail screen service

- [x] 2.1 Create `mail-screen/`:
  - `pyproject.toml` with pinned versions in step with gmail-triggers;
  - a `Dockerfile` with `base`, `test` and final stages, installing `lollo-common` from its build context, non-root, read-only;
  - `.dockerignore`;
  - `src/lollo_mail_screen/` with `__main__`, `config` (`MAIL_SCREEN_URL`, `MAIL_SCREEN_MODEL`, `MAIL_SCREEN_API_KEY`, `MAIL_SCREEN_DAILY_CAP`, `SCREEN_TOKEN_*`), `app` and `logs`.

  Verify that `docker build --target test` succeeds and the final image starts with only the tokens set.
- [x] 2.2 Implement the visible-text extraction and part splitting (D4) and the fixed checks (D5). Verify with pytest on synthetic emails:
  - each hiding technique in D5 gives `hidden_text`;
  - tag characters give `invisible_chars`, while a Persian name with a zero-width non-joiner gives nothing;
  - Gmail- and Outlook-style forwards and replies split into `own`/`forwarded`/`quoted`;
  - a plain/HTML mismatch, a different reply-to domain and an unverified sender each give their code.
- [x] 2.3 Implement the judge client (D6) against an OpenAI-compatible endpoint, with the policy in `policy.md`. It must handle the schema fallback, the timeout, the concurrency limit and the daily cap per caller. Verify with pytest using `httpx.MockTransport`:
  - a valid answer is accepted;
  - prose, unknown codes, a 500, a timeout and an over-cap call each give an incomplete verdict;
  - the request holds the parts as JSON-quoted blocks and sends no tools;
  - no answer text reaches the verdict.
- [x] 2.4 Implement levels (D7) and the routes:
  - `POST /screen/v1/check` and `GET /screen/v1/status` behind `guard_sources` with `SCREEN_TOKEN_<SOURCE>`;
  - `/healthz`;
  - `BodyLimit` at 256 KiB.

  Verify with pytest for each scenario in `specs/mail-screen/verdicts` and `specs/lollo-services/request-limits`. That includes 401 without a token, refusal with `Origin`, 413 over the cap with no model call, "High needs both kinds of evidence", and "No model configured".
- [x] 2.5 Add the logging rule: caller, level, codes, complete and time only. Add a pytest that screens an email with known sender, subject and body and asserts that none of them is in the captured logs. Verify that `tests/run-sidecar.sh mail-screen` passes.
- [x] 2.6 Write `mail-screen/README.md` (Files, How it plugs in, Rules, Build and test, a diagram) with the `AGENTS.md` pointer and `CLAUDE.md` symlink. Verify that `node scripts/check-doc-links.mjs` passes.

## 3. Wiring the service into stacks

- [x] 3.1 Add `compose/mail-screen.yml`:
  - profiles `["lollo-gmail-triggers"]`, image `${LOLLO_IMAGE_MAIL_SCREEN:-lollo-mail-screen:local}`, the `lollo-common` build context;
  - read-only, `cap_drop: [ALL]`, `no-new-privileges`, non-root, no volumes, default network only;
  - `extra_hosts: host.docker.internal:host-gateway`, the model settings and `SCREEN_TOKEN_GMAIL_TRIGGERS`.

  Add it to the compose wrapper's list. Pass `SCREEN_TOKEN: ${SCREEN_TOKEN_GMAIL_TRIGGERS:-}` and `SCREEN_URL: http://lollo-mail-screen:8000` in `compose/gmail-triggers.yml` (`MAIL_SCREEN_*` names are the service's model settings only). Verify with a `tests/run.sh` test that renders a stack with `lollo-gmail-triggers` and finds the service hardened, and one without it that finds no service.
- [x] 3.2 In `lib/common.sh`:
  - add `SCREEN_SOURCES` and `ensure_screen_tokens` (made once, never rotated);
  - read `MAIL_SCREEN_URL`, `MAIL_SCREEN_MODEL` and `MAIL_SCREEN_DAILY_CAP` via `cfg`/`env_get` (stack over `config.env`);
  - read the key from `.secrets/mail-screen-api-key` and pass it as `-e MAIL_SCREEN_API_KEY`, never in argv;
  - add `check_mail_screen` (hardening; token holders, format and uniqueness against `LOLLO_EXECUTOR_TOKEN` and the notify tokens; key holders) to `check_stack`.

  Verify with new tests:
  - `test_check_refuses_mail_screen_*` for each refusal in the spec;
  - `test_up_makes_the_screen_token_once`;
  - `test_the_screen_key_never_reaches_argv` (asserted through the docker stub's argv log).

  Run `tests/run.sh` and the shellcheck line from CLAUDE.md.
- [x] 3.3 Add `MAIL_SCREEN_URL`, `MAIL_SCREEN_MODEL` and `MAIL_SCREEN_DAILY_CAP` to `config.env.example` with comments (any OpenAI-compatible endpoint; every inbox mail goes there). Add `mail-screen` to `release/images` and to `tests/run-sidecar.sh`, add a CI job and list it in `ci-passed`'s `needs`. Verify that `tests/run.sh test_ci_gate_` passes and `tests/run-sidecar.sh mail-screen` runs from a clean clone.
- [x] 3.4 Update the docs:
  - `compose/README.md` (the overlay and its variables);
  - CONTRIBUTING.md (the per-profile `check_stack` table; how adding an internal service without a page differs from "Adding a lollo sidecar"; the screen in the internal-API notes);
  - ARCHITECTURE.md and `docs/architecture.md` (container, network, who calls it);
  - the `lollo-rozzo-overview` diagram;
  - a "Mail screen" directive in AGENTS.md (no text in verdicts or logs, token per caller, key only in the service, detection never a boundary).

  Verify that `node scripts/check-doc-links.mjs` passes.

## 4. Evaluation

- [x] 4.1 Add `python -m lollo_mail_screen.eval <folder>` (D14). It reads `*.eml` or a JSONL and prints counts and shares per level and per code, never email text. Verify with pytest on a synthetic folder of 10 emails: the printed shares match, and no email text appears in stdout or stderr.
- [x] 4.2 Add converter scripts in `mail-screen/eval/` for LLMail-Inject, BIPIA's email set and AgentDojo's workspace injections. Each writes the JSONL from a downloaded copy and never fetches anything itself. Document how to run the evaluation as a one-off container in `mail-screen/README.md`. Verify each converter on a three-record synthetic file that follows the dataset's format.
- [x] 4.3 Run the evaluation with the operator's chosen model on the converted sets and a sample of the operator's own mail (kept out of the repository; the operator chose the public sets only, recorded in D7). Record the shares (numbers only, no email text) in the change's notes, and set D7's thresholds from them. Verify that injections reaching `suspect` or above and harmless mail reaching `high` are written down, and that the defaults in code match the recorded choice.

## 5. Screening in Gmail triggers

- [x] 5.1 Extend `google.py`:
  - `message_full(id)`: `format=full`, MIME walk to decoded `text/plain`/`text/html` capped as in D3, attachment names and types;
  - `can_write` from the token's scopes;
  - `ensure_labels`, `label`, `quarantine` and `release` via `labels.list`/`labels.create`/`messages.modify`.

  Update the module's docstring: bodies only with screening on, only for the screen. Verify with pytest through `httpx.MockTransport`: multipart, nested and base64url bodies decode; label ids are found by name or created; quarantine adds `SPAM` and removes `INBOX`; no write is attempted without a write scope.
- [x] 5.2 Add the store tables and state from D10 (`screen_queue`, `verdicts`, `held_review`, `quarantine`, `trusted_senders`, the `screen_on`, `spam_move` and failure keys) with a migration. Verify with pytest: an old database opens with screening off and empty tables, and nothing in any table holds body text (assert on a screened synthetic message).
- [x] 5.3 Add a screening client (`SCREEN_TOKEN`, `/screen/v1/check`, `/screen/v1/status`) that maps every error or timeout to "unscreened". Add the poller's screening stage (D10): queue, per-poll limit, one-hour expiry, concurrency 4, actions via `action_for`, trusted senders from `ALLOWED_USERS` plus the list, verified with `dmarc_verified`. Matching waits for a verdict or expiry. Verify with pytest for each scenario under "Every new inbox message is screened", "Trusted senders are exact and verified", "The action follows level and sender" and "Screening never stops mail".
- [x] 5.4 Hold suspect mail from strangers and skip quarantined mail in planning. Add release and dismiss for held mail, and release for quarantined mail (back to the inbox, labels swapped, runs started within the hourly limit). Prune quarantine entries Gmail no longer has. Verify with pytest for each scenario under "Flagged mail from strangers waits for the person" and "Quarantined mail can be released", including the person's own forward running at once.
- [x] 5.5 Change the request rows and notes (D11). Verify with pytest in `test_triggers.py`:
  - rows carry `screen=<level>` with codes, or `unscreened`;
  - shortened rows keep id and level;
  - the extra note appears only when a row is above clean;
  - the 8000-character invariant holds with 30 flagged rows.
- [x] 5.6 Add notices: one per poll for newly held or quarantined mail (counts and a link to the review list, never subject or body), and one when screening has failed for an hour plus one when it recovers. Logs hold ids, levels and codes only. Verify with a fake notifier in pytest, and extend the "fake body never reaches requests, pages or logs" test to screened mail.
- [x] 5.7 Change the page:
  - the screening switch (refused without a configured model) and the Spam-move switch, both with CSRF;
  - the read-only grant warning naming Settings → Google's "organize" level and what it gives agents;
  - the trusted-sender list (full addresses only, at most 100);
  - the held and quarantine lists with escaped one-line sender and subject, codes, days left, and release and dismiss buttons;
  - the unscreened count.

  Verify with pytest in `test_app.py` for the scenarios under "Screening is the person's switch", "Write access is reported, not required" and "Trusted senders are exact and verified", plus CSRF and Fetch Metadata refusals on the new forms.
- [x] 5.8 Update the docs:
  - `gmail-triggers/README.md`: Files; Rules (bodies only for the screen; trust is exact and verified; Spam only for strangers at high; never stop mail); the `check_gmail_triggers` notes on `SCREEN_TOKEN`.
  - `docs/gmail-triggers.md`:
    - "Using it": the switch, levels, labels, review lists, trusted senders;
    - "Running it": the model settings and the key file;
    - "Security model": detection, not a boundary; every inbox mail goes to the chosen model; `organize` widens agents' rights; a misled agent can still release mail; Spam is deleted after 30 days; how to undo by hand.
  - The `gmail-triggers-flow` and `gmail-triggers-architecture` diagrams.

  Verify that `tests/run-sidecar.sh gmail-triggers` and `node scripts/check-doc-links.mjs` pass.

## 6. Agent skill

- [x] 6.1 Add `agent-skills/handling-flagged-mail/SKILL.md` (D15) with generic text and a name that matches no upstream skill, and list it in `agent-skills/README.md`. Verify with the agent-skills "Build and test" checks and `tests/run.sh test_skills_`.

## 7. Integration checks

- [ ] 7.1 On the `lollito` test stack (tests/local-stack.md, on an engine with no real stack), with a local model:
  - turn screening on;
  - send synthetic test mails to the test account: clean, hidden-text forward from the person's own address, hidden-text from a stranger, polite invoice request;
  - check the labels, the Spam move, the review lists, the notices and the triggered requests' rows;
  - stop `lollo-mail-screen` and check that a trigger still runs marked `unscreened`.

  Record the results, with no real addresses, in the PR description.

  Partly done on 2026-12-28, on a maintainer's stack with a real Gmail account and a local model, not on `lollito`:
  - screening turned on from the page;
  - an ordinary mail from a stranger: `clean`, complete, left as it was, its runs free to go ahead;
  - a stranger's mail asking for data to be sent: `suspect` (`asks_send_data@own`), complete, the label written, held for the person.

  Read from the two services' logs; the model answered each in about 1.5 seconds. Still to check: both hidden-text mails, the invoice request, the Spam move, the review lists and notices on the page, the triggered requests' rows, and a trigger running `unscreened` with `lollo-mail-screen` stopped.
- [ ] 7.2 Check whether Lettuce's `gmail_search` finds quarantined mail with an ordinary query and with `in:anywhere`. Write the result into `docs/gmail-triggers.md`'s security model, replacing the "expected" wording in design D9.
- [x] 7.3 Run every command in the "Build and test" sections of the folders touched (lib, compose, gmail-triggers, mail-screen, lollo-common's seven suites, agent-skills), `tests/run.sh`, the shellcheck line and `node scripts/check-doc-links.mjs`. Verify that all pass.

## 8. Text extraction shared through lollo-common

A refactor (design D16): the verdicts and the prompt sent to the model do not change. No caller, token, profile, Compose, spec, check, level, code, limit value, `policy.md` or `/screen/v1/` change.

- [x] 8.1 Before touching the code, capture today's prompts. Add `mail-screen/tests/test_prompt.py` with its cases, and `mail-screen/tests/prompts.json` with the `user_message` output of each case, written from the code as it is now:
  - plain only; HTML only; hidden text (an element and a comment); a reply; a forward; a plain/HTML mismatch;
  - a part over 12,000 characters;
  - an email over 32,000 in total with own, quoted, forwarded and hidden text, so one block is cut short by the total and a later one is empty and marked `[cut]`;
  - runs of spaces and blank lines, so the clean-up before the cut is covered.

  Build the long bodies in the test, and keep the length and SHA-256 of those prompts instead of their text. Use synthetic emails with the placeholder addresses only. Verify that the test passes on the unchanged code, and that it fails when `MAX_BLOCK_CHARS` is changed by one (then undo that).
- [x] 8.2 Move `mail-screen/src/lollo_mail_screen/extract.py` to `lollo-common/src/lollo_common/mailtext.py` with `git mv`, its logic unchanged. Update the imports in `checks.py`, `judge.py`, `screen.py`, `tests/test_checks.py`, `tests/test_judge.py` and `tests/test_prompt.py`, and the mention of `extract.py` in `checks.py`'s docstring. Leave no copy or re-export. Verify that:
  - `git diff -M` shows the move with no change to the logic;
  - `git grep -nE "lollo_mail_screen\.extract|from \.extract|extract\.py" -- mail-screen lollo-common ':!*.md'` finds nothing;
  - `tests/run-sidecar.sh mail-screen` passes with `prompts.json` untouched.
- [x] 8.3 Move `MAX_BLOCK_CHARS`, `MAX_PROMPT_CHARS` and `_quoted`'s clean-up and cutting into `mailtext.py`. Add `Block`, `judge_blocks` and `shown_blocks` there, build `user_message` from `judge_blocks`, and write the caller's contract in the module's docstring (all in D16). Verify with pytest in `mail-screen/tests/test_prompt.py`:
  - every captured prompt is identical, with `prompts.json` untouched;
  - for every case, each `shown_blocks` text equals the JSON string under that part's heading in the prompt, and its `cut` matches the `[cut]` marker, the cut cases included;
  - `shown_blocks` holds no hidden text, HTML comment or alt text, and is the same whether or not `mismatch` is set in `judge_blocks`;
  - an email whose HTML shows nothing gives no shown block, even when its plain body has text;
  - the blocks come in D16's order, and together hold at most `MAX_PROMPT_CHARS` characters.

  Check too that `judge.py` no longer defines a limit on the email's text or cleans it up.
- [x] 8.4 Update the docs:
  - `lollo-common/README.md`: the intro's list, a `mailtext.py` row in Files, and "Who uses what" (the mail screen uses it today; Gmail triggers does not).
  - `mail-screen/README.md`: drop the `extract.py` row and point to `lollo_common.mailtext`; the "fixed checks" heading; the judge's paragraph on the two limits; and "Build and test", which must say to run this suite before changing `lollo_common.mailtext`, because its tests are here.

  Add no other file to `lollo-common/`. Verify that `node scripts/check-doc-links.mjs` passes, that `git grep -n "extract\.py" -- mail-screen lollo-common` finds nothing, and that `git status --short lollo-common` lists only `README.md` and `mailtext.py` (no `build/`).
- [x] 8.5 Run the eight suites in `lollo-common/README.md`'s "Build and test" (they include `mail-screen` and `gmail-triggers`), `tests/run.sh`, `node scripts/check-doc-links.mjs` and `openspec validate screen-mail-for-injection --strict`, on a Docker engine that runs no real stack. Verify that all pass, and report any that fail or could not run.

## Workflow follow-up

- Review the change, then archive it with `openspec archive screen-mail-for-injection` and check that `openspec/specs/mail-screen/verdicts`, `gmail-triggers/mail-screening` and `lollo-services/request-limits` hold the new requirements.
