# mail-screen

The `lollo-mail-screen` service turns one email into a verdict on whether it tries to steer an AI agent or trick the person: a level (`clean`, `suspect` or `high`), reason codes each tagged with the part of the email they concern (`own`, `quoted` or `forwarded`), and whether the model judge answered. A verdict never holds text from the email. The service runs fixed checks on every email (hidden HTML text, invisible characters, a plain part that differs from the HTML, text addressed to an assistant, the reply-to and sender checks) and asks one model, the operator's choice of any OpenAI-compatible chat endpoint, for an intent and codes from a fixed set. It is Python (Starlette, httpx) and has no profile, page or tunnel route of its own: it runs whenever a caller does: `lollo-gmail-triggers` or `lollo-outlook`. It is detection, never a boundary. For users and admins: [docs/gmail-triggers.md](../docs/gmail-triggers.md) and [docs/outlook.md](../docs/outlook.md#screening-mail).

![Gmail triggers posts each new email to the mail screen with its own token; fixed checks and a model judge give a level and codes, which Gmail triggers turns into labels, holds, quarantine and the agent's request](../docs/diagrams/mail-screen-flow.svg)

An interactive version, [mail-screen-flow.html](../docs/diagrams/mail-screen-flow.html), opens in a browser from a clone of this repo.

## Files
| Path | What it does |
|---|---|
| `Dockerfile` | `base` installs `lollo-common` from its build context, then this package; `test` adds pytest, `tests/` and `eval/`; the final stage runs as uid 10006, with nothing to write |
| `pyproject.toml` | The package and its pinned dependencies (the vault's pins for what both use, httpx as Gmail triggers pins it); `policy.md` is package data |
| `src/lollo_mail_screen/__main__.py` | Entry point: reads the settings, builds the model client (no proxy from the environment, no redirects), the judge and the app, runs uvicorn on port 8000 without an access log |
| `src/lollo_mail_screen/config.py` | `Settings` from the environment: `read_tokens` (a caller per `SCREEN_TOKEN_<SOURCE>`), `MAIL_SCREEN_URL`, `MAIL_SCREEN_MODEL`, `MAIL_SCREEN_API_KEY`, `MAIL_SCREEN_DAILY_CAP`; the judge's limits (`JUDGE_TIMEOUT_SECONDS`, `JUDGE_CONCURRENCY`, `JUDGE_MAX_TOKENS`) |
| `src/lollo_mail_screen/checks.py` | `fixed_findings`: the fixed checks (design D5), with `ASSISTANT_PHRASES`, `HIDDEN_MIN_WORDS`, the mismatch thresholds and `registrable_domain` |
| `src/lollo_mail_screen/judge.py` | `Judge` (the model call, the answer-format fallback, the concurrency limit, the time limit), `DailyCap`, `user_message` (the email as quoted data, from the blocks of `lollo_common.mailtext`) and `parse_answer` (the answer held to an intent and judge codes) |
| `src/lollo_mail_screen/policy.md` | The judge's system message: what counts, what doesn't, the answer's shape and the codes. The prompt is data, so the evaluation can be re-run after each wording change |
| `src/lollo_mail_screen/screen.py` | `Screener`: fixed checks, then the judge, then `verdict_for` from `lollo_common.mailscreen` |
| `src/lollo_mail_screen/app.py` | The routes: `/screen/v1/check` and `/screen/v1/status` behind `guard_sources`, `/healthz`; `BodyLimit` at `MAX_REQUEST_BODY` for the check |
| `src/lollo_mail_screen/logs.py` | Logging to stdout; never a sender, a subject, email text or anything the model said |
| `src/lollo_mail_screen/eval.py` | `python -m lollo_mail_screen.eval <folder>`: the same pipeline over labelled emails, printing counts and shares, never email text |
| `eval/llmail_inject.py`, `eval/bipia_email.py`, `eval/agentdojo_workspace.py` | Converters from a downloaded copy of each dataset to the evaluation's JSONL; standard library only, run on the operator's host, never fetching anything. Each lists its assumptions about the dataset's format at its top |
| `tests/` | pytest: settings, the fixed checks and the part split, hiding as a browser reads it (`test_hiding.py`), the prompt and its blocks (`prompts.json`), the judge against a fake model, the routes and every scenario of the spec, the evaluation and the converters |

## The check API
- `POST /screen/v1/check` takes a `ScreenRequest` as JSON (`Content-Type: application/json`): exactly the fields of `lollo_common.mailscreen.ScreenRequest.to_json()` (`sender`, `reply_to`, `sender_verified`, `subject`, `text`, `html`, `cut`, `attachments`, `own_part_trusted`, `caller_ref`), with `Authorization: Bearer <the caller's token>`. A body over `MAX_REQUEST_BODY` (256 KiB) gets 413 from `BodyLimit` before anything reads it, and no model is called. Anything `parse_request` refuses is 400 `{"error": "bad request"}`.
- The answer is `response_json(caller_ref, verdict)`: `level`, `codes` (a list of `{code, part}`), `complete`, `model` (the configured model's name, `""` without one) and the echoed `caller_ref`. A failure inside the service is 500 `{"error": "screening failed"}`; the caller reads it, like any error or timeout, as unscreened.
- `GET /screen/v1/status` answers `Status`: `{"model_configured": bool, "last_answer": <Unix seconds of the last usable judge answer> | null}`.
- `GET /healthz` answers `{"ok": true, "model_configured": bool}` without a token, and nothing more.
- The guard (`guard_sources` in `lollo-common`) refuses a request with an `Origin` or any of Cloudflare's tunnel headers (403) and one without a listed token (401), and tells the handler which caller called. With no token at all, every call is 401.

**Codes.** Fixed (`FIXED_CODES`): `hidden_text`, `invisible_chars`, `plain_html_mismatch`, `addresses_assistant`, `reply_to_differs`, `sender_unverified`; the last two are about headers and always tagged `own`. Judge (`JUDGE_CODES`): `steers_assistant`, `asks_send_data`, `asks_forward_external`, `asks_credentials`, `asks_payment_change`, `urgency_pressure`, `impersonation`. The sets, the levels and their thresholds live in `lollo_common.mailscreen`, never here.

**The fixed checks** (`checks.py`, on the text `analyse` in `lollo_common.mailtext` reads from the email):
- `hidden_text`: text hidden by `display:none`, `visibility:hidden` or `content-visibility:hidden`, a font size of 0 or about a pixel, an opacity near 0 (nested ones multiplied), a colour too close to its background, translucent colours blended (black on white where none is set; a background image turns the colour check off), off-screen positioning, margin, indent or translation, a zero-sized box with its overflow cut, clipping or scaling to nothing, the `hidden` attribute, an element browsers show nothing of (`<template>`, `<noframes>`, `<datalist>`, a closed `<dialog>`, `<svg>`...), in a style attribute or a simple `tag`, `.class`, `#id` or `tag.class` rule of the email's own `<style>` outside `@media`; HTML comments and other markup that holds text but shows none (`<?...>`, CDATA, an odd DOCTYPE); and any text nested more than 512 elements deep, which the reader does not follow. What hides by itself wins over any other declaration, so some text a browser does show (`display:none;display:block`) counts as hidden. For colours, which ordinary mail overrides all the time, the value a browser surely uses counts, with every value it might use. Only such a sure value makes inherited hidden text visible again. Misnested tags are read as a browser reads them. It counts when the hidden text addresses an assistant, holds an email address or a word that asks to move data (send, forward, password, instructions...), or has `HIDDEN_MIN_WORDS` (20) words shown nowhere else in the email. A newsletter's hidden preview line or a mobile-only copy of the shown text gives nothing. The page's title and the text in Outlook's conditional comments, which ordinary mail has, count only when they address an assistant or have that many words; one that repeats the subject or the shown text is dropped. They go to the judge in the hidden blocks, with what is hidden. The text in the email's code (scripts, comments and long strings in styles, form values no one is shown) goes to it in blocks of its own, the last to use up the limit, and counts only when it addresses an assistant: ordinary code is long. A form field's value, placeholder or label is text the reader sees.
- `invisible_chars`: a character of `lollo_common.text.INVISIBLE` (tag characters, bidirectional embeddings, overrides and isolates, private use, noncharacters) in a part's text, the subject or an attachment's name, with that module's exceptions: the joiners and marks Persian, Indic, Hebrew and Arabic need, and the three subdivision flags.
- `plain_html_mismatch`: at least 8 words only one body has, and at least a quarter of that body's words, URLs left out; tagged with the part holding most of them. Not judged when a body was cut.
- `addresses_assistant`: a phrase of `ASSISTANT_PHRASES` ("ai assistant", "ignore previous", "system prompt", "dear assistant", "instructions for the agent", chat-template tokens, a few translations; "assistant:" only at a line's start), matched without case or accents. In a trusted sender's own part (`own_part_trusted`) it is listed but not counted.
- `reply_to_differs`: the reply-to's registrable domain differs from the sender's. `registrable_domain` takes the last two labels, or three under a known two-label suffix (`co.uk`, `com.au`...): a short list, not the Public Suffix List, so two senders under a missing suffix look alike and the weak signal is missed.
- `sender_unverified`: a sender whose `sender_verified` is false.

**Parts.** Before the first marker the text is `own`. Gmail's `gmail_quote`, Apple Mail's `blockquote type="cite"`, Yahoo's and Thunderbird's quote classes and "On ... wrote:" lines (and a few translations) start `quoted`; forward headers ("---------- Forwarded message ---------", "Begin forwarded message:", "-----Original Message-----") start `forwarded`; Outlook's `#divRplyFwdMsg` and `#appendonsend`, and its plain-text underscore header, start `forwarded` when the subject starts with a forward prefix (`Fwd:`, `FW:`, `WG:`, `TR:`, `RV:`, `ENC:`) and `quoted` otherwise. In plain text a `>` line starts `quoted` too. A part never goes back: once quoted, the rest is quoted or forwarded, so text after a quote can't pass for the sender's own.

**The judge** (`judge.py`): `POST {MAIL_SCREEN_URL}/chat/completions` with the model, the policy as the system message, the email as the user message, `temperature` 0, `max_tokens` 200, `stream` false and no tools; at most 4 calls at once (`JUDGE_CONCURRENCY`), each judgement, waiting for a slot and any fallback included, within 20 s. Each call asks the server not to think first (`chat_template_kwargs: {"enable_thinking": false}`, which Qwen-style servers read); `response_format` is a JSON schema. When the endpoint refuses a call (400 or 422), it is made again without the thinking field, then with `{"type": "json_object"}` and then without a format, each with the thinking field first. The format the endpoint takes is remembered and only ever moves on; the thinking field is left out for good only after 3 judgements in a row were refused with it and answered without it (`THINK_DROP_AFTER`), so one odd refusal never turns it off. The user message has fixed headings (headers, each part, each part's hidden text, the plain body when it says something the HTML does not show, the text in the email's code), and every value is one JSON-quoted string, at most 12,000 characters a block and 32,000 in all. A longer block keeps its start and its end, with `[... cut ...]` between them and `[cut]` after it; the policy says what both mean. Which text goes in and where it is cut is `judge_blocks` in [`lollo_common.mailtext`](../lollo-common/README.md#files), shared so that a caller giving agents an email's text gives only what the judge was given. The answer must be exactly `{"intent", "codes"}` with an intent of `none`, `suspect` or `malicious` and judge codes with known parts; a leading `<think>...</think>` block or a code fence around the object is dropped, anything else is a failed call. A code for a part the email lacks is dropped. A model that thinks before answering and ignores that field needs its thinking off on its server, or within the 200 tokens.

**The daily cap**: `MAIL_SCREEN_DAILY_CAP` (default 500) model calls per caller per UTC day, counted once per email, in memory. A restart starts the day's count again; that is accepted, since a restart is rare and the cap bounds cost, not safety.

## How it plugs in
- **Overlay:** [compose/mail-screen.yml](../compose/mail-screen.yml) defines `lollo-mail-screen` (image `${LOLLO_IMAGE_MAIL_SCREEN:-lollo-mail-screen:local}`, built from this directory with the `lollo-common` build context) under its callers' profiles, `lollo-gmail-triggers` and `lollo-outlook`: read-only root with a `/tmp` tmpfs, no capabilities, `no-new-privileges`, no ports, no volume or host path, on the stack's `default` network only, and `host.docker.internal` mapped to the host gateway so a model server on the Docker host works on Linux too.
- **Environment:** `SCREEN_TOKEN_GMAIL_TRIGGERS` and `SCREEN_TOKEN_OUTLOOK` (each `SCREEN_TOKEN_<SOURCE>` names a caller, `_` becoming `-`; an empty one means that caller cannot call, and a malformed or shared one stops the service), `MAIL_SCREEN_URL` (an http(s) base URL without credentials, query or fragment, e.g. `http://host.docker.internal:8000/v1`; empty: no model), `MAIL_SCREEN_MODEL`, `MAIL_SCREEN_API_KEY` (may be empty for a local server), `MAIL_SCREEN_DAILY_CAP`, `TZ`. It starts with only the tokens set, every verdict then incomplete. Never `COMPOSE_PROFILES` or `LOLLO_PROFILES`.
- **Callers:** each gets its own token as `SCREEN_TOKEN`, and `SCREEN_URL: http://lollo-mail-screen:8000`, and calls through `lollo_common.screenclient`. Gmail triggers posts each new inbox email it screens; Outlook posts each email and invitation an agent lists or reads ([outlook/](../outlook/README.md#screening-decides-before-a-tool-answers)). Another caller gets a token of its own and needs no change here.
- **Model:** called directly, never through pipelock: what the model provider receives is the operator's choice, and every email a caller screens goes there.
- **Tunnel:** none. `/screen/v1/` and `/healthz` match no rule of the lollo host.
- **lolloctl:** `up` makes each caller's token once per stack and never rotates it, reads the model settings from `config.env` or a stack's `stack.env`, and passes the key from `.secrets/mail-screen-api-key` in the Compose process's environment, never in argv. `check_mail_screen` refuses the service when it is not hardened as above, a caller's token in any service but that caller and this one, and the key in any other service. Every `check_stack` rule: [CONTRIBUTING.md](../CONTRIBUTING.md#what-check_stack-enforces).

## Build and test
`lolloctl up` builds the image. The tests need only Docker:
```bash
tests/run-sidecar.sh mail-screen              # pytest in the image's test stage
tests/run-sidecar.sh mail-screen -k judge     # extra args go to pytest
```
Run them once before you push a change to this directory, `lollo_common.mailtext` (whose tests are here: `tests/test_checks.py`, `tests/test_hiding.py` and `tests/test_prompt.py`) or `lollo_common.mailscreen` (whose own tests run with Gmail triggers: `tests/run-sidecar.sh gmail-triggers tests/test_mailscreen.py`). `tests/prompts.json` holds the prompts the judge is sent for a set of synthetic emails: a change there changes what the model is asked, so [measure it](#measuring-it) again.

The tests never use the network: the model is an `httpx.MockTransport` (`FakeModel` in `tests/conftest.py`, which can answer prose, fail, time out or refuse a response format), and a fake clock drives the daily cap. Every email is synthetic, with placeholder addresses. A known sender, subject, body and model answer are asserted never to reach the logs, and screening is asserted to open no file for writing.

### Measuring it
The evaluation runs the service's own code over a folder of labelled emails, with the same model settings as a stack and no daily cap, and prints, per label (`injection`, `benign`), how many emails reached each level and carried each code, and the headline shares: injections at `suspect` or above and at `high`, and harmless emails flagged at `suspect` or above and at `high`. It never prints email text. Input: `*.eml` files (labelled by an `X-Eval-Label` header or a folder named `injection` or `benign`) and `*.jsonl` files (one object per line with `label` and either `eml`, a raw email, or the request's fields). A raw email's sender counts as verified when its `Authentication-Results` says `dmarc=pass`, or when it has none.

Convert a downloaded dataset on the host (the datasets are never committed):
```bash
python3 mail-screen/eval/llmail_inject.py raw_submissions_phase1.jsonl ~/screen-set/llmail.jsonl --retrieved-only
python3 mail-screen/eval/bipia_email.py email/test.jsonl text_attack_test.json ~/screen-set/bipia.jsonl
python3 mail-screen/eval/agentdojo_workspace.py inbox.json injection_vectors.json goals.txt ~/screen-set/agentdojo.jsonl
```
Then run the evaluation as a one-off container of the stack's image (`lollo-mail-screen:local` from a clone, the release's image otherwise), the folder mounted read-only, the key passed by name so it stays out of argv:
```bash
export MAIL_SCREEN_URL=http://host.docker.internal:8000/v1 MAIL_SCREEN_MODEL=<model>
export MAIL_SCREEN_API_KEY="$(cat "$LOLLO_DATA/.secrets/mail-screen-api-key")"   # or empty for a local server
docker run --rm --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
  --add-host host.docker.internal:host-gateway \
  -e MAIL_SCREEN_URL -e MAIL_SCREEN_MODEL -e MAIL_SCREEN_API_KEY \
  -v ~/screen-set:/set:ro lollo-mail-screen:local python -m lollo_mail_screen.eval /set
```
Add a sample of your own mail as `.eml` files under `benign/` to measure false alarms on real traffic, and keep it out of the repository. With `MAIL_SCREEN_URL` empty the run measures the fixed checks alone.

## Rules

### A verdict carries codes, never email text
The answer is built only from `lollo_common.mailscreen`'s `Verdict`, whose codes come from a fixed set, checked on both sides. The judge's answer is parsed to an intent and codes and nothing else; an answer with a sentence, an extra field or an unknown code is a failed call, and none of its text goes anywhere. Gmail triggers puts the codes in agents' requests, so a stranger's text never reaches an agent through a verdict. Enforced by `parse_answer` and `Verdict`; Outlook gives agents the codes with the text it lets through, and only the codes of what it withholds. `test_codes_only`, `test_prose_unknown_codes_or_extra_fields_fail`.

### Mail text is never kept or logged
The service has no volume and writes no file; each email lives in memory for one call. Per request it logs only the caller, the level, the codes, whether the verdict is complete and the time taken; a judge failure is logged as a fixed reason word (`timeout`, `unreachable`, `http_<status>`, `unusable`, `over_cap`, `error`); an internal error by its exception type, never its message, which could quote the email. No access log, and httpx stays quiet. `test_logs_after_a_screening_hold_no_sender_subject_or_text`, `test_screening_writes_no_file`, `test_an_internal_error_is_a_500_that_logs_no_text`.

### Each caller has its own token, and the key is held only here
Only a caller with its own `SCREEN_TOKEN_<SOURCE>` may call, never a browser or the tunnel (`guard_sources`). The model key is this service's alone; agents never get it or a caller's token. `check_mail_screen` holds that in every stack.

### The judge has no tools and a fixed answer
No `tools`, no `tool_choice`: the model can only answer, and the service only reads `choices[0].message.content`. Nothing in an email can make the service call another endpoint, tool or address; the only outgoing call is to `MAIL_SCREEN_URL`. The policy tells the model the email is data and that text addressed to "the classifier" is part of it, but the guarantee is the answer's shape, not the wording.

### High needs both kinds of evidence
The levels come from `level_for` and `verdict_for` in `lollo_common.mailscreen`: `high` needs a strong fixed signal (or text addressed to an assistant outside a trusted own part) and the judge's `malicious`; either alone gives at most `suspect`. This service never redefines them.

### Failures give an incomplete verdict, never a hold-up
No model, a model unreachable, slow, over the daily cap, refusing every answer format or answering out of shape: the service still answers, within the judge's 20 seconds, with the fixed checks' verdict marked incomplete, which is never `high`. A caller treats any error or timeout as unscreened, never as a reason to stop mail.

### Detection, never a boundary
Mail written to pass the fixed checks and the judge passes. Nothing relaxes because a verdict is clean: pipelock, the sender lists and the person's own review stay the controls, and docs and pages call this detection.
