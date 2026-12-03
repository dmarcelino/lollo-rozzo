# Proposal

## Why

A person can mark `google.com` "Keep me signed in" on the browser's Sites page. Every later task of every agent in the stack then starts signed in to Google (`SECURITY_AUDIT.md`, SEC-104). Two things are wrong today:

- **The warning says less than is true.** It says the sign-in "also signs agents in to every site that offers Sign in with Google". It does not say that the same sign-in opens the person's Gmail, Drive and Google account settings in the browser, and that Lettuce's Google limits (the allowed recipients, the chosen services) do not apply there: those limits live in `google-mcp`, not in the browser.
- **There is no smaller choice.** A person who only wants agents to pass "Sign in with Google" on other sites must hand over the whole account. A misled agent (a page that carries instructions) can then read and send mail as the person, with no vault approval.

Everything else of SEC-104 is already covered by how the browser works: a task starts signed out, a task's state is dropped when it ends, and a task ends after 15 minutes without use. This change is about the one case that remains: a kept identity provider.

## What Changes

- **The warning is corrected.** The confirm step on the Sites page, `docs/browser.md` and `browser/README.md` say what a kept `google.com` gives: agents sign in as the person to sites that offer "Sign in with Google", and, only when the person permits it, they reach Gmail, Drive and the account's settings in the browser, outside Lettuce's Google limits.
- **A kept Google sign-in is for sign-in pages only, by default.** In a task that loaded the kept `google.com` sign-in, the browser's service refuses every request to a `google.com` host other than Google's sign-in pages and the few paths other sites' sign-in forms need. The task still signs in to other sites with Google.
- **"Sign in with Google" asks for the person's identity only.** In such a task, a request for Google's authorisation page that asks for more than the identity scopes (`openid`, `email`, `profile`) is refused, so a site cannot be given a token for the person's mail or files.
- **The person can permit more.** A new switch for `google.com` on the Sites page, off by default, lifts both limits: "Agents may use the whole Google account". It is changed only on the person's page, never through MCP, and has its own confirm step with the corrected warning.
- **Refusals are visible.** The agent's tool result says why a Google page did not load and where the person can change it; the audit log records the refusal.
- **BREAKING for stacks that already keep `google.com`:** after the upgrade their agents can no longer open Gmail, Drive or other `google.com` pages in the browser until the person ticks the new switch. Signing in to other sites with Google keeps working.

Not in this change: other identity providers (only `google.com` is one today), sign-ins the person types during a hand-off (they last one task), a per-agent or per-task scope for kept sign-ins, and the vault's "always allow" (the other parts of SEC-104).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `browser/sessions`: the requirement "Keeping the identity provider's site is warned about" changes (what the warning must say), and requirements are added for the sign-in-only limit, the identity-only scope check, the person's switch, and how a refusal is reported.

## Impact

- **Code:** `browser/service/src/lollo_browser/sessions.py` (a third per-site setting, for identity provider sites only), `tasks.py` (a request route and a landing check on tasks that loaded the kept sign-in), `page.py` and `templates/sites.html` (the switch, its confirm step, the new text), the tool-result note and the audit record. No change to the engine image, its Chromium policy, pipelock, Compose or `lolloctl`.
- **Tests:** `browser/service/tests/test_sessions.py`, `test_page.py`, `test_tools.py`; one case in `browser/acceptance/` with a local stand-in for the identity provider.
- **Docs:** `docs/browser.md`, `browser/README.md` (Rules and "Tasks, sessions and kept sign-ins"). `CLAUDE.md` does not change: the directive "per-site settings and kept sign-ins change only on the person's page, never through MCP" already covers the new switch.
- **People:** see BREAKING above. With the switch off, an agent in a task with the kept Google sign-in cannot use Google Search, Maps or other `google.com` pages either; a task without the kept sign-in is not affected.
- **Upstream Lettuce:** untouched.
