# Proposal

## Why

The second security audit (`SECURITY_AUDIT.md`) found four places where the person's approval covers less than they think, plus two small defects in how sidecars handle text from outside. Each fix is small and none takes away anything people use:

- **SEC-105.** A held checkout is approved on whatever the order has become. While the hand-off waits, the agent can still change the quantity or the address, on the held tab, on another tab of the same task, or from another task that loaded the same kept sign-in.
- **SEC-107.** News Radar's confirmation covers a site, not what is read. An agent can add a source for an attacker's feed on a code host the person already confirmed, and it reports at once.
- **SEC-108 (part 1).** The vault releases the person's own Google login to an agent with only a warning. With it an agent could likely complete the stack's Cloudflare Access sign-in and act as the person on every lollo page. The current detection also misses common item shapes.
- **SEC-119.** One regular expression in News Radar's field cleaner takes quadratic time; a few hundred kilobytes of `<a` stall the whole service.
- **SEC-117.** Invisible characters (Unicode tag characters, bidirectional overrides) pass `one_line`, so a subject can read "Invoice 42" in a log while the model also gets a hidden sentence.

## What Changes

- **A held checkout freezes the site's session.** While a checkout hand-off is pending, the browser refuses acting tools (click, type, select, key, secret, code) on every tab of that task that is on the held site, and on tabs on that site in any other task that loaded a kept sign-in for it; it refuses opening or navigating to that site there too. Reading (snapshots, screenshots, scrolling) stays allowed. Closing the held tab withdraws the hand-off, which lifts the freeze.
- **A monitor's confirmation covers its URLs.** Confirming a monitor records the exact URLs its sources read. A `monitor_put` that makes an active monitor read a URL outside that set returns it to awaiting confirmation with a notice. A `source_put` (a revert included) that changes the URL of a source an active monitor reads is held for the person, as a move to another site is today. Removing a source, and changes to selectors, interval, filters or schedule that keep every URL, apply at once. The page shows each source's URL, with the host in punycode, and presents the agent's name as the agent's claim.
- **The vault never releases the person's own Google login.** A login for a Google-family site whose username is one of the stack's `ALLOWED_USERS` or is empty, a login with no website whose username is one of them, and any secret whose notes or custom fields hold both a Google-family address and one of those users, is refused to agents, with or without asking and whatever "Agents may use it without asking" says. The tool result tells the agent to ask the person to sign in during a browser hand-off. Other Google logins (another account) keep today's warning, and a login with neither a website nor a username (an API key, a Wi-Fi password) is shared as today. The refusal is recorded in the vault's audit log and shown on the secret's page.
- **News Radar's markup check runs in linear time** on a field capped before decoding.
- **Invisible and direction-changing characters are dropped** from text that `one_line` cleans: tag characters (except inside an emoji flag), bidirectional embeddings, overrides and isolates, private-use characters and noncharacters. Joiners and direction marks that Persian, Indic, Hebrew and Arabic text need stay.

Not in this change: order fingerprints and a post-checkout comparison (the medium half of SEC-105), the vault checking where a request comes from (SEC-108 part 2, SEC-118), passkey-bound approvals, scoping kept sign-ins per task (SEC-104), and the operator-side escapes in `lolloctl` (change `audit-and-editor-gaps`).

## Capabilities

### New Capabilities

- `lollo-services/untrusted-text`: how the lollo sidecars clean text from outside (mail headers, fetched fields, the executor, notifications) before it reaches a prompt, a page, a notice or a log.

### Modified Capabilities

- `browser/checkout`: a pending checkout hand-off freezes acting on the held site's session; closing the held tab withdraws it.
- `news-radar/monitors`: confirmation covers each source's URL, not only its site; a URL change on a monitored source is held; the page shows URLs; field cleaning is bounded.
- `vault-identity-logins`: the person's own Google login is refused to agents instead of warned about; detection covers more item shapes.

## Impact

- **Code:** `browser/service/src/lollo_browser/tasks.py`, `handoffs.py` and the hand-off template; `news-radar/src/lollo_news_radar/service.py`, `store.py` (a confirmed-URL table, with a migration), `extract.py`, `templates/index.html`; `vault/src/lollo_vault/kinds.py`, `service.py`, the secret and audit templates; `lollo-common/src/lollo_common/text.py`, and the browser's own copy of the one-line cleaner.
- **Tests:** `browser/service/tests/test_checkout.py`; `news-radar/tests/test_confirm.py`, `test_extract.py`; `vault/tests/test_service.py` and `test_app.py` for the refusal across item shapes and both delivery paths; `lollo-common` has no tests of its own, so the cleaner is tested from the sidecars' suites (Gmail triggers' and News Radar's).
- **Docs:** `docs/browser.md` and `browser/README.md` (the freeze), `docs/news-radar.md` and `news-radar/README.md` (URL confirmation), `docs/vault.md` and `vault/README.md` (the refusal), `lollo-common/README.md` (what `one_line` drops).
- **People:** an agent cannot change an order while it waits for the person; a monitor's moved feed waits for one tap; an agent that needs the person's own Google sign-in asks for a hand-off. Nothing else changes.
- **Upstream Lettuce:** untouched. No new MCP tool, network, volume or route.
