# Proposal

## Why

When a stack's zone has Cloudflare's Email Address Obfuscation on (Scrape Shield, on by default for many zones), Cloudflare rewrites every email address in a lollo page's HTML into `[email protected]` and injects a script that should restore it in the browser. The lollo pages allow no such script (the landing page allows none at all), so the person reads `Signed in as [email protected]` in every footer, and the same placeholder wherever a page shows an address: a Gmail trigger's senders, who answered a browser hand-off, who asked to erase the vault, who added a News Radar source. Nothing in the repo handles this today; the operator's only fix is a zone setting most never look for.

## What Changes

- **Every lollo page opts out of Email Address Obfuscation.** Each service's page template keeps the whole body between Cloudflare's opt-out comments, `<!--email_off-->` right after `<body>` and `<!--/email_off-->` right before `</body>`, so every address the page shows reaches the browser as written and Cloudflare injects no decoder script. This covers the landing page, the vault, Gmail triggers, News Radar, notifications, the browser's page and the code editor gate's error page.
- **The whole body, not each address.** Addresses come from many places (the signed-in email, mail senders, who answered or asked, text agents and outside sites wrote) and new ones get added; one region per page covers them all, including those not written yet.
- **A test keeps it so.** An offline test fails when a page template with a `<body>` lacks either comment, so a new service or page cannot forget it. The landing and notifications suites assert that the rendered signed-in email sits inside the region.
- **Documented.** The rule goes into `lollo-common/README.md`'s "Rules", its one-line form into the "Lollo pages" directive in `CLAUDE.md`, and `docs/operations.md`'s troubleshooting table says what `[email protected]` on a page means.

Not in this change: Lettuce's own pages (upstream; its UI gets addresses as JSON, which Cloudflare does not rewrite), the `Cache-Control: no-transform` header (it would turn off every Cloudflare transformation, not only this one; see `design.md`), and the Outlook and Mini Apps pages, which are not on `main` yet: the test makes them adopt the same markers when they merge.

## Capabilities

### New Capabilities

- `lollo-services/email-obfuscation`: lollo pages show email addresses as written behind Cloudflare, whatever the zone's Email Address Obfuscation setting.

### Modified Capabilities

None.

## Impact

- **Code:** the page templates `landing/src/lollo_landing/templates/base.html`, `vault/src/lollo_vault/templates/base.html`, `gmail-triggers/src/gmail_triggers/templates/base.html`, `news-radar/src/lollo_news_radar/templates/base.html`, `notifications/src/lollo_notifications/templates/base.html`, `browser/service/src/lollo_browser/templates/base.html` and `code-server/src/code_server_gate/templates/error.html`. No Python changes: every page already renders through one of these.
- **Tests:** a new offline test in `tests/run.sh`; one assertion each in `landing/tests/test_landing.py` and `notifications/tests/test_page.py`. Existing assertions on `Signed in as {EMAIL}` keep passing, since the text inside the region is unchanged.
- **Docs:** `lollo-common/README.md` (Rules), `CLAUDE.md` (the "Lollo pages" directive), `docs/operations.md` (troubleshooting row).
- **Images:** every sidecar image whose template changes is rebuilt; `lollo-common` is untouched, apart from its README.
- **Operators:** nothing to do. Zones with obfuscation on show addresses again after the update; zones with it off see no difference. The pages' HTML grows by two comments.
- **Upstream Lettuce:** untouched.
