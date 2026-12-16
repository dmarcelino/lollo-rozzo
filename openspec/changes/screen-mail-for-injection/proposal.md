# Proposal

## Why

Email is the easiest way for a stranger to reach an agent. Anyone who can send the person mail can put text in front of an agent that reads Gmail, and with Gmail triggers that mail can start a turn with nobody watching. Today the only defence is marking subjects as untrusted text. Nothing looks at what a mail actually says, so hidden text addressed to an AI, or a polite request to forward invoices elsewhere, reaches the agent unremarked. Detection is imperfect, but each attempt caught, and every attempt made visible, is better than none, as long as a wrong verdict is cheap and nobody mistakes the screen for a boundary.

## What Changes

- **A new internal service, `lollo-mail-screen`.** It turns one email into a verdict: a level (clean, suspect, high) and reason codes, each naming the part of the mail it concerns (the sender's own text, or quoted or forwarded text). Fixed checks run first: hidden HTML text, invisible characters, a plain-text part that differs from the HTML one, a reply-to that differs from the sender, a failed sender check, text addressed to an AI. Then a model judge reads the mail against a written policy. The judge has no tools and may answer only with a level and codes from fixed lists. The service never returns, stores or logs mail text. It has no page and no tunnel route. Each caller has its own token. Gmail triggers is the only caller in this change.
- **Screening in Gmail triggers, switched on and off by the person.** With the switch on, every new message in the inbox goes through the screen, not only mail that matches a rule. The sidecar fetches message bodies only for this purpose, and never stores, logs or forwards them. With the switch off, it reads metadata only, as today.
- **The action follows confidence and sender:**
  - *Suspect:* the mail gets the Gmail label `Lollo/Suspect`, and trigger runs for it wait for the person on the page.
  - *High:* the mail gets `Lollo/Quarantined` and moves to Spam. Agents' default searches no longer find it, and no trigger run starts. The page lists it with a "release" button until Gmail deletes it. A second switch, on by default, can keep high-confidence mail in the inbox with the label only.
  - *Trusted senders* are still screened and labelled, but are never moved to Spam and their runs are never held. Trusted means exact addresses that pass Gmail's sender check: the person's own addresses (`ALLOWED_USERS`) and a list the person keeps on the page.
- **The verdict reaches the agent.** Each email row in a trigger's request carries its level and reason codes. The request tells the agent to do what the sender asked, to treat flagged parts (a forwarded mail, for instance) as material and never as orders, and to mention a flag in its reply. A person who forwards a mail to their agent asking for an opinion gets the opinion, with a warning if the forwarded mail was hostile.
- **Mail is never stopped by a failure.** When the screen or its model is down, over its daily cap or unconfigured, mail stays where it is, unlabelled, and trigger runs go ahead marked "unscreened". A failure that lasts an hour sends the person one notice.
- **Write access is shown, not taken.** Gmail triggers keeps using the token from Lettuce's Settings → Google. Labels and moves need Gmail's "organize" level or higher. When screening is on and the grant is read-only, screening still runs and still holds trigger runs and adds verdicts to them, but changes nothing in Gmail, and the page says what to change in Settings → Google.
- **The model is the operator's choice.** Any OpenAI-compatible endpoint works: a local server or a hosted router. It is set once for every stack in `config.env`, with the key kept with lolloctl's other secrets.
- **An evaluation harness.** It scores the verdict layer on a folder of labelled emails (public injection sets plus the operator's own sample), so the thresholds for Spam are measured before the actions are turned on.

## Capabilities

### New Capabilities
- `mail-screen/verdicts`: the screening service. Covers who may call it, what a verdict holds, how the fixed checks and the judge combine into a level, what the service keeps out of verdicts and logs, and how it fails.
- `gmail-triggers/mail-screening`: screening in Gmail triggers. Covers the switch and the grant, which mail is screened, the labels and the Spam move, trusted senders, held and released mail, the verdict in trigger requests, notices, and behaviour when the screen fails.

### Modified Capabilities
- `lollo-services/request-limits`: the list of lollo services held to the body cap gains the mail screen.

## Impact

- **Code:**
  - New `mail-screen/` (Python, Starlette, httpx, `lollo-common`) with a `test` stage and an `eval` command.
  - `gmail-triggers/`: full-message fetch, MIME parts, label and Spam calls, screening stage in the poller, store tables, page sections, request rows.
  - `lollo-common/`: a small shared module for the verdict's shape and the action policy, and one for the text the judge reads of an email (extraction and length limits), which a later Outlook caller can reuse.
  - `compose/mail-screen.yml`, `compose/gmail-triggers.yml`, `lib/common.sh` (tokens, `check_mail_screen`, the compose wrapper's list).
  - `release/images`, `tests/run-sidecar.sh`, `.github/workflows/ci.yml`, `config.env.example`, and an agent skill line on what the labels mean.
- **Operations:**
  - The first `up` after the upgrade makes a token for Gmail triggers in `stack.env` and recreates `lollo-gmail-triggers` once.
  - The service starts with Gmail triggers. Without a configured model it reports "not configured", and the page cannot turn screening on.
  - Every screened mail costs one model call: the daily cap bounds the cost. Mail is sent to the model the operator chose, including mail no agent would have read.
- **People:**
  - A switch and a trusted-sender list on the Gmail triggers page.
  - Labels and Spam moves in their Gmail.
  - A review list for held and quarantined mail.
  - Notices.
- **Docs:**
  - `docs/gmail-triggers.md` (using it, running it, security model), the `mail-screen/` and `gmail-triggers/` READMEs and diagrams.
  - ARCHITECTURE.md, docs/architecture.md and `lollo-rozzo-overview`.
  - The Gmail triggers line and a new mail-screen line in AGENTS.md, and CONTRIBUTING's upstream exceptions. The text never claims more than detection.
- **Out of scope:**
  - The Outlook sidecar (PR 85), which can later call the same service.
  - Calendar, Docs and Drive content.
  - Screening what agents read through `google-mcp` at read time, an upstream path.
  - Any guarantee that a misled agent cannot release or re-read quarantined mail.
