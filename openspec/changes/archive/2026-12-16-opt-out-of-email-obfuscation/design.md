# Design

## Context

See `proposal.md` for why. What shapes the approach:

- Each lollo service renders every HTML response through one function (`page()` or the equivalent) from one Jinja environment, and every full page extends that service's `base.html`. The exception is the code editor gate, whose only page, `error.html`, is a full document of its own. The partials (`_box.html`, `_run.html`, `_decide.html`, `_group.html`, `_checkout_note.html`) are only included or imported into pages, never served alone.
- Every environment is built with `select_autoescape(default=True)`, so a rendered value's `<` and `>` reach the HTML as `&lt;` and `&gt;`.
- Cloudflare's documentation for Email Address Obfuscation: an address between `<!--email_off-->` and `<!--/email_off-->` is left alone; addresses in tag attributes (except an `a` tag's `href`), and in `script`, `noscript`, `textarea`, `xmp` and `head`, are never rewritten; a response with `Cache-Control: no-transform` is not rewritten at all.
- The local test stack (`tests/local-stack.md`) has no Cloudflare in front of it, so only a real zone can show the rewrite.

## Goals / Non-Goals

**Goals:**
- Every address the lollo pages show reaches the browser as written, with no zone setting for the operator to change.
- One mechanism that also covers addresses in pages and text not written yet.

**Non-Goals:**
- Hiding addresses from scrapers. The pages sit behind Cloudflare Access, so only signed-in people read them; obfuscation protects nothing there.
- Lettuce's pages and any page a lollo service does not render (the code editor itself).

## Decisions

### 1. One region around the whole body, in each page template

`<!--email_off-->` goes on the line after `<body>` and `<!--/email_off-->` on the line before `</body>`, in the six `base.html` templates and in the code editor gate's `error.html`. Every page, its partials and its error page are then covered.

- *Alternative: wrap each address.* About a dozen places show an address today (the footer, Gmail triggers' senders, the browser's `answered_by` and audit `by`, the vault's `erase.by`, News Radar's `added_by`), and many more show text that may hold one (mail subjects, secret names, monitor and site text written by agents or sites). Each new one would need remembering. Rejected.
- *Alternative: add the comments in `page()` or in `lollo-common`.* Inserting them into the rendered string after `<body>` puts string surgery into seven services, or adds a helper to `lollo-common` that the code editor gate does not use. The template is where the body is; the test in decision 3 keeps the templates honest. Rejected.
- *Alternative: send `Cache-Control: no-transform`.* One header in the shared security headers would stop the rewrite for every response. It also tells Cloudflare and every other intermediary to change nothing else in the response, which is broader than this problem, and the request was for the comments. Not chosen; it stays the fallback if Cloudflare ever stops honouring the comments for large regions (see Risks).

### 2. Escaping keeps the region closed

Rendered text cannot contain a literal `<!--`, because autoescaping turns `<` into `&lt;`. A value written to close the region early (`<!--/email_off-->`) therefore reaches the page as visible text and the region still ends before `</body>`. No new code: the spec's second requirement holds as long as every environment keeps `select_autoescape(default=True)`, which the decision-3 test also checks. No template marks a rendered value `| safe` and no service builds `Markup(` today; the test fails if either appears.

### 3. One offline test, plus an assertion in two suites

`tests/run.sh` gets `test_pages_opt_out_of_email_obfuscation`. It walks the repo's page templates (`*/src/*/templates/*.html` and `*/service/src/*/templates/*.html`, skipping `upstream/` and `data/`) and, for each template that holds `<body`:
- asserts that `<!--email_off-->` is the first non-blank content after the `<body>` tag and `<!--/email_off-->` the last before `</body>`, each exactly once;
- names the template on failure.

It also asserts that every `Environment(` under those services' `src/` passes `select_autoescape(default=True)`, and that no template uses `| safe` and no service source calls `Markup(`. Plain Bash with `grep` and `awk`, no GNU-only flags, like the rest of `tests/run.sh`.

The landing and notifications suites already render the signed-in footer; each gets an assertion that `<!--email_off-->` comes before `Signed in as {EMAIL}` and `<!--/email_off-->` after it. That shows the region survives rendering, which the template check alone does not.

### 4. Where the rule is written

A short "Rules" section in `lollo-common/README.md` (beside "The lollo pages refuse same-origin script", which is where the other every-page rules live) gives the rule, its reason, the escaping it depends on and the test. The "Lollo pages" directive in `CLAUDE.md` (`AGENTS.md`, which it links to) gains its one-line form. `docs/operations.md` gets a troubleshooting row for operators on an older release: `[email protected]` on a lollo page is Cloudflare's Email Address Obfuscation; update, or turn it off for the lollo hostname. Editing `lollo-common/README.md` adds no file to `lollo-common/`, so the docs rule about images holds.

## Risks / Trade-offs

- [Cloudflare's docs show the comments around one address; a region spanning a whole body is not shown there] → Check it once on a real zone with obfuscation on (task 3.1): view the page's source and confirm the addresses are there as written, with no `/cdn-cgi/l/email-protection` link and no `email-decode` script. If Cloudflare does not honour a large region, switch to `Cache-Control: no-transform` (decision 1) in a follow-up.
- [A page whose body is built outside its service's `base.html`, added later] → the decision-3 test checks every template with a `<body`, whatever its name.
- [The Outlook and Mini Apps pages, on other branches] → once merged, the test fails until their templates get the same comments; the person merging adds them.
- [Mini Apps' app documents, which agents write and the apps host serves] → not lollo page templates, so not covered here. An address in an app is still rewritten on a zone with obfuscation on; that change decides for itself.

## Migration Plan

None. The next `lolloctl up` (from a clone) or release pull serves the new pages. Rolling back restores the placeholder on zones with obfuscation on, and changes nothing else.
