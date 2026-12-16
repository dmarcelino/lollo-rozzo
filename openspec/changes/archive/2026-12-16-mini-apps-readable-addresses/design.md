# Design

## Context

See `proposal.md` for why. What shapes the approach:

- `app_document` in `app.py` is the only route that serves agent-written HTML. `document.build` inlines the SDK and the libraries after `<head>` (or where one would start) and leaves the rest of the agent's HTML as it is. The response already sends `Cache-Control: no-store`.
- Cloudflare's [documentation for Email Address Obfuscation](https://developers.cloudflare.com/waf/tools/scrape-shield/email-address-obfuscation/) (read 2026-12-16): it does not apply to a response with `Cache-Control: no-transform`, nor to addresses in `script`, `noscript`, `textarea`, `xmp` and `head`, in attributes other than an `a` tag's `href`, or in anything not served as HTML. So what an app gets from `whoami` or `lollo.store` (JSON) or keeps in its script was never rewritten; only an address in the document's own markup was.
- The document's policy is `script-src 'unsafe-inline'` with no host, so the decoder script Cloudflare adds never runs there.
- `mailto:` in an app, tried on 2026-12-16 in headless Chrome 159 with a page framed and sandboxed as the document is (`allow-scripts allow-forms`): a click gives "Navigation to external protocol blocked by sandbox". The same link in a frame with no sandbox reaches the mail handler.
- The same click in a real app does more harm (found in task 3.2, same day and Chrome): the shell page's own `frame-src 'self'` blocks the navigation first, the frame loads a second time, and the shell counts that and closes the app ("This app left its page, so it was closed"). No mail handler runs. A `mailto:` link is therefore not harmless.

## Goals / Non-Goals

**Goals:**
- Fix it once, where every app passes, so it depends on no agent remembering anything.
- Leave agents' HTML as they wrote it.

**Non-Goals:**
- Stopping what the operator's zone does to other hosts or pages.
- A general check for links the sandbox blocks (`tel:`, `sms:`, app schemes).

## Decisions

### 1. `no-transform` on the document, not the opt-out comments

`app_document` sends `Cache-Control: no-store, no-transform`.

- *Alternative: `<!--email_off-->` around the body, as the lollo pages do.* Those are our templates, with one `<body>` and escaped values. An app is a whole file an agent wrote: it may have no `<body>` tag or no closing one, or hold the closing comment itself, and wrapping it means editing HTML with patterns. Rejected.
- *Alternative: teach agents to add the comments.* They cannot see the result, a forgotten one fails silently, and saved apps stay broken. Rejected.
- *Alternative: a zone setting or Configuration Rule made by `lolloctl`.* It needs another Cloudflare permission, for what a header does. Rejected.

`opt-out-of-email-obfuscation` turned this header down for the lollo pages as broader than the problem. Here the breadth is wanted: nothing in between has a reason to change an app's document, and its policy would block most of what could be added.

### 2. The lost compression is accepted and measured

Cloudflare [does not compress](https://developers.cloudflare.com/speed/optimization/content/compression/) a `no-transform` response, and the service sends documents uncompressed. The largest case is a version at the 384 KiB limit plus the SDK and both libraries. Each open is one such download, as `no-store` already makes it. The sizes, plain and gzipped, go into `mini-apps/README.md` with the rule, so a later decision starts from numbers.

- *Alternative: gzip in the service.* Cloudflare keeps an origin's gzip under stated conditions but does not say so for `no-transform` in particular, and it adds code to every open. Left for a change of its own if the sizes prove a problem.

### 3. One narrow `mailto:` warning

`lint.py` gets `MAILTO`, which matches `href`, `=`, an optional `${`, an optional quote or backtick, then `mailto:`, ignoring case. Like the outside-address check it reads the whole page, so it sees markup, htm templates and `a.href = "mailto:..."` alike; prose without an `href=` does not match. An `href` whose `mailto:` comes from a variable is missed, which is the accepted side of narrow patterns (`mini-apps-agent-feedback`, decision 1).

Its sentence comes right after the outside-address one in the fixed order: "A mailto: link opens no email, and following one closes the app: show the address as text the person can select." It quotes nothing from the app.

- *Alternative: add `allow-top-navigation-to-custom-protocols` to the sandbox.* It would not be enough (the shell's `frame-src` would have to allow `mailto:` too), it would let agent-written code open other programs on the person's device, and widening the sandbox is against `mini-apps/README.md`'s rules. Rejected.

### 4. What the skill says

One bullet in "The file", after the one about `alert`: write email addresses normally, as text; nothing needs adding to protect them; a `mailto:` link opens no email and closes the app. It does not explain Cloudflare: an agent that reads of the rewriting may try to work around it.

### 5. New requirements, not edits of existing ones

"The warnings checked" lists every warning, and "The skill teaches the format and the limits" what the skill says. The second is being rewritten by `mini-apps-per-person-store`, and a MODIFIED block replaces the whole requirement at archive, so two changes editing it would undo one another. Both additions here are requirements of their own.

## Risks / Trade-offs

- [The header works only as Cloudflare documents it, and the local test stack has no Cloudflare in front] → One check on a real zone with obfuscation on (task 3.3). If addresses are still rewritten, stop and record it; the fallback is turning the feature off for the apps host with a Configuration Rule.
- [Larger downloads on a phone] → Measured (decision 2); gzip in the service is the next step if needed.
- [Other browsers may treat `mailto:` in a sandbox differently] → Only Chrome was tried. Plain text works everywhere, so the advice holds either way; the docs name Chrome as what was tested.
- [Someone later sets `Cache-Control` on the document anew and drops `no-transform`] → `test_app.py` asserts the header, and the README rule says why.

## Migration Plan

The next `lolloctl up` (from a clone) or release brings the header, which applies to saved apps at once; `lolloctl skills` brings the skill. Rolling back restores the placeholder on zones with obfuscation on and changes no data.
