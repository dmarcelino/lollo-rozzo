# Tasks

`tests/run.sh` needs GNU `realpath`, `find` and `nproc`: run it on Linux or in CI, not on a plain macOS shell. `tests/run-sidecar.sh` needs Docker. Before starting, read the "Rules" of `lollo-common/README.md` and of each service's README whose template changes, and "Writing docs" in `CONTRIBUTING.md`.

## 1. The guard test

- [x] 1.1 Add `test_pages_opt_out_of_email_obfuscation` to `tests/run.sh` (design decision 3): for every `*/src/*/templates/*.html` and `*/service/src/*/templates/*.html` under `$ROOT` (not `upstream/` or `data/`) that holds `<body`, assert `<!--email_off-->` is the first non-blank content after the `<body>` tag and `<!--/email_off-->` the last before `</body>`, each exactly once, naming the template on failure; assert every `Environment(` in those services' `src/` uses `select_autoescape(default=True)`, no template holds `| safe` and no service source calls `Markup(`. Verify: `tests/run.sh test_pages_opt_out_of_email_obfuscation` fails and names all seven page templates before group 2, and `shellcheck -x tests/run.sh` is clean.

## 2. The opt-out in every page

- [x] 2.1 In `landing/src/lollo_landing/templates/base.html`, put `<!--email_off-->` on its own line right after `<body>` and `<!--/email_off-->` right before `</body>`. In `landing/tests/test_landing.py`, beside the `Signed in as {EMAIL}` assertion, assert `<!--email_off-->` comes before it and `<!--/email_off-->` after it in `r.text`. Verify: `tests/run-sidecar.sh landing` passes.
- [x] 2.2 The same in `notifications/src/lollo_notifications/templates/base.html`, with the same assertion beside `Signed in as {EMAIL}` in `notifications/tests/test_page.py`. Verify: `tests/run-sidecar.sh notifications` passes.
- [x] 2.3 The same comments in `vault/src/lollo_vault/templates/base.html`, `gmail-triggers/src/gmail_triggers/templates/base.html`, `news-radar/src/lollo_news_radar/templates/base.html` and `browser/service/src/lollo_browser/templates/base.html`. Verify: `tests/run-sidecar.sh vault`, `tests/run-sidecar.sh gmail-triggers`, `tests/run-sidecar.sh news-radar` and `tests/run-sidecar.sh browser` pass.
- [x] 2.4 The same comments in `code-server/src/code_server_gate/templates/error.html`. Verify: `tests/run-sidecar.sh code-server` passes.
- [x] 2.5 Verify: `tests/run.sh test_pages_opt_out_of_email_obfuscation` now passes, and `grep -rn 'email_off' --include=*.html . | grep -v '^./upstream\|^./data'` lists exactly fourteen lines, two per page template.

## 3. Documentation

- [x] 3.1 In `lollo-common/README.md`, under "Rules" after "The lollo pages refuse same-origin script", add "Addresses reach the page as written" (design decision 4): every page template keeps its whole body between `<!--email_off-->` and `<!--/email_off-->`, because Cloudflare's Email Address Obfuscation would otherwise replace every address with `[email protected]` and the pages refuse the script that restores it; it depends on autoescaping, so no `| safe` or `Markup(`; `test_pages_opt_out_of_email_obfuscation` enforces it. Do not add any other file to `lollo-common/`. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.
- [x] 3.2 In `AGENTS.md` (which `CLAUDE.md` links to), extend the "Lollo pages" directive with the rule's one-line form (every page keeps its body between Cloudflare's `email_off` comments) and a link to the new section. Verify: `node scripts/check-doc-links.mjs` reports 0 problems and the anchor resolves.
- [x] 3.3 In `docs/operations.md`'s troubleshooting table, add a row: a lollo page shows `[email protected]` → Cloudflare's Email Address Obfuscation on the zone; update the lollo, or turn it off for the lollo hostname; Lettuce's pages are not affected. Keep the file name and existing headings. Verify: `node scripts/check-doc-links.mjs` reports 0 problems.

## 4. Integration checks

- [x] 4.1 Run the full offline suite and the lint. Verify: `tests/run.sh` and the `shellcheck` command in `CLAUDE.md`'s Commands pass.
- [ ] 4.2 With a person, on a stack behind a real Cloudflare zone with Email Address Obfuscation on (the local test stack has no Cloudflare in front of it): open the landing page, a Gmail trigger's history and the browser's audit, and view their source. Verify: the signed-in email and the other addresses appear as written, and there is no `/cdn-cgi/l/email-protection` link and no `email-decode` script. If Cloudflare still rewrites inside the region, stop and record it: the fallback (`Cache-Control: no-transform`, design decision 1) is a separate change.
