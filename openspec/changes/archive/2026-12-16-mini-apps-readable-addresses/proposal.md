# Proposal

## Why

On a zone with Cloudflare's Email Address Obfuscation on, an email address an agent typed into a Mini App's HTML reaches the person as `[email protected]`: Cloudflare rewrites the app document on its way out, and the document's policy blocks the script that would restore the address. The lollo pages were fixed with opt-out comments in their templates (`opt-out-of-email-obfuscation`), which left app documents, written by agents, to this change. The agent cannot see the problem, since its HTML is correct when it saves it, so guidance alone would not fix it, nor repair apps already saved.

## What Changes

- **App documents reach the browser as the service built them.** The service sends every app document with `Cache-Control: no-transform`, for which Cloudflare leaves addresses alone. It covers every app, including those already saved, with nothing for agents or operators to do.
- **The skill says how to show an address.** Write it normally, with no opt-out comments, entities or "name (at) domain", and as text the person can select, not a `mailto:` link: those open no email, and a tap on one closes the app.
- **A save warning for `mailto:` links**, beside the existing ones, so an agent that used one learns it at once.
- **Documented:** the rule in `mini-apps/README.md`, its one-line form in `AGENTS.md`, the guide's list of what the agent is warned about, and the `[email protected]` troubleshooting row, which covers apps too.

Accepted cost: `no-transform` also stops Cloudflare compressing app documents, so an app opens with a larger download, most noticeably with Chart.js. It is measured and recorded, not worked around (see `design.md`).

Not in this change: letting `mailto:` links work (it would need a wider sandbox), a copy button or any new SDK call, and compression in the service.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `mini-apps/isolation`: app documents are served so that nothing between the service and the browser rewrites them.
- `mini-apps/agent-tools`: the skill teaches how to show an email address, and a save warns about `mailto:` links.

## Impact

- **Code:** one header in `mini-apps/src/lollo_mini_apps/app.py` (the document route); one pattern and one sentence in `mini-apps/src/lollo_mini_apps/lint.py`.
- **Skill:** `agent-skills/mini-apps/SKILL.md`. Running stacks get it with `lolloctl skills`.
- **Tests:** `mini-apps/tests/test_app.py` and `mini-apps/tests/test_lint.py`.
- **Docs:** `mini-apps/README.md`, `AGENTS.md`, `docs/mini-apps.md`, `docs/operations.md`.
- **Images:** only `lollo-mini-apps` is rebuilt.
- **Operators and people:** nothing to do after the update. Saved apps show their addresses the next time they are opened.
- **Other changes in progress:** `mini-apps-per-person-store` rewrites "The skill teaches the format and the limits"; this change adds requirements of its own instead of editing that one, so either can be archived first.
- **Upstream Lettuce:** untouched.
