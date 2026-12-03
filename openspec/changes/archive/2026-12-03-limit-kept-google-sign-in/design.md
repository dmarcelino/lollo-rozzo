# Design

## Context

See `proposal.md` for the motivation. What shapes the approach (read in the code, not assumed):

- A task is one Playwright context. `start_task` (`tasks.py`) calls `self.sessions.initial_state()`, which returns the merged storage state of every kept site and the set of sites it loaded, then `new_context(**self.context_options(state))`. The service uses no request routing today.
- `sessions.py` holds `IDENTITY_PROVIDER_SITES = frozenset({"google.com"})` and `is_identity_provider(site)`. Per-site settings are booleans in `settings.json` (`keep_signed_in`, `may_checkout`), written by `_update(site, **changes)`, which drops false keys. Only the page's POST handlers call the setters.
- `page.py` (`site_save`) already has a confirm step for the identity provider: it renders `sites.html` with `confirm_idp` until `confirm_identity_provider=on` arrives.
- The engine's Chromium policy (`URLBlocklist`) and the browser's pipelock are fixed when the engine starts and are the same for every task. They cannot follow a per-site switch that the person changes at run time, and they must not: the engine has no knowledge of settings.
- Agents drive the browser only through MCP tools. No tool evaluates script, and none changes settings. A page's own script runs in the renderer and cannot touch the service's routing.
- Rules that apply: never a `proxy` option on a context; no tool that evaluates script; settings change only on the person's page; secret values never in a tool result or log; docs never claim more than is true.

## Goals / Non-Goals

**Goals:**

- A person can keep Google signed in so that agents pass "Sign in with Google", without giving agents the mailbox, the files or the account.
- The page tells the truth about both choices.
- The whole account stays possible, as an explicit choice of the person.

**Non-Goals:**

- Limiting what an agent does on a site it signed in to with Google. That site sees the person; this change does not alter that.
- A general per-site allow-list of paths for every kept sign-in.
- Limiting a sign-in the person types during a hand-off, or a sign-in with vault values. Both last one task and need the person at the time.
- Hiding the limit from a hostile page. The limit protects the person's Google data; a page can see that a Google request failed.

## Decisions

### 1. The service enforces it, per task, with request routing

When `initial_state()` reports that the kept state of an identity provider site was loaded and the whole account is not permitted, `start_task` adds a route to the context before any page opens (`context.route` with a predicate on the request's host). The handler aborts a request to a limited host and lets every other request continue. Tasks without that kept state get no route, so their behaviour and cost do not change.

*Why here:* it is the only layer that knows both the task and the person's setting. It is outside the renderer and outside the agent's tools.

*Alternatives considered:*
- *Engine policy (`URLBlocklist`) or the browser's pipelock.* Static and stack-wide; they would also block signed-out Google for every task.
- *Load only some cookies.* Does not work: the session on `accounts.google.com` is what signs the browser in to every other Google service, so any state that passes "Sign in with Google" also opens Gmail.
- *Send the request without cookies.* Playwright does not let a route replace the `Cookie` header, and Google would start a sign-in redirect that the kept session completes.
- *A separate context for sign-in.* Cookies do not cross contexts, so the other site would not see the sign-in.

### 2. What "sign-in pages" means

The limit applies to hosts whose registrable domain is an identity provider site (`google.com` and every subdomain). Of those, allowed:

- `accounts.google.com`: the sign-in, account chooser and consent pages, and the scripts and endpoints of the "Sign in with Google" button.
- `www.google.com/recaptcha/`: other sites' sign-in forms load it.
- `apis.google.com/js/`: the static scripts of the older "Sign in with Google" button (`platform.js`, `api.js`), which some sites still use. Allowed provisionally, pending task 1.1's recorded run; the comment beside `SIGN_IN_PAGES` says so.

Everything else on `google.com` is refused: `mail`, `drive`, `docs`, `myaccount`, `calendar`, `contacts`, `photos`, `script`, `takeout`, `www` and `apis` (other than the paths above) and any host not named.

The allow-list is a constant beside `IDENTITY_PROVIDER_SITES`, keyed by provider site, so a later provider needs data and not new code.

*To confirm during implementation (task 1.1):* this list comes from how Google's sign-in works in general, not from a recorded run in this stack. One manual sign-in to a real site with the limit on must confirm that no other `google.com` path is needed, and whether `apis.google.com/js/` (allowed provisionally, so that sites with the older button keep signing in) is. Add or remove a path only when that run shows it, and record why beside the constant. Until then the list is not confirmed by a real flow.

### 3. A landing check backs the route

Playwright's routing may not call the handler for the later hops of a redirect chain. A sign-in page could then send the tab to `mail.google.com` (for example through a `continue` parameter) without the handler seeing it.

So the limit has a second layer in the existing `framenavigated` hook: when the main frame of a limited task lands on a limited host, the service navigates the tab to `about:blank` and marks the refusal, before a tool can return the page; a frame the page embeds is sent to `about:blank` alone, so the site around it keeps working. *(Changed in review: blanking the whole tab for an embedded frame, or for an image or script whose redirect reached the provider, broke ordinary pages with ads tags.)* Tools that read a tab (snapshot, screenshot, text) check the tab's frames first and refuse while one is on a limited host.

*Answered in implementation (task 1.2):* Playwright 1.65 calls the route only for the first URL of a redirect chain (`test_a_redirect_from_a_sign_in_page_to_the_mailbox_shows_nothing` records it with the real Chromium of the test stage, and the acceptance case sees the hop reach the fixture). The landing check stays.

That answer opened a gap in decision 4: a site whose server redirects to the authorisation page for a wider scope is not routed, and the page Google then shows (its consent page, under `/signin/oauth/`, carrying Google's state, not the scopes) passes the landing check. So a third layer sits between the two: the page's `request` event fires for every hop of a redirect (`redirected_from`), and a navigation's hop the verdict refuses sends the tab (or the embedded frame) to `about:blank` at once, before a consent page can be read or clicked; hops of images, scripts and beacons are left to the route. Tools refuse while the tab is on its way there. What it cannot stop: the hop has already left, so when Google answers at once with a code (scopes the person granted that site before, with no consent page), the site gets it. The guide states that gap.

Requests that never become a page (a script's `fetch` to a limited host after a redirect) return data only to that host's own origin or to a page allowed by the host's CORS rules; the agent has no tool to read them. WebSockets get the same predicate through `context.route_web_socket`.

Service workers: a kept state holds cookies and origin storage, not service workers, and a new context starts with none. A worker for a limited host can only be registered by a page of that host, which the limit refuses.

### 4. Authorisation requests are checked for scope

With only the host rule, a site could still send the tab to Google's authorisation page and ask for access to mail; the kept session would let an agent click "Allow", and the site would hold a token for the mailbox that outlives the task.

In a limited task, a request to an authorisation path on `accounts.google.com` (`/o/oauth2/auth`, `/o/oauth2/v2/auth`, `/signin/oauth`), or any request to an allowed host that carries a `scope` parameter, is allowed only when its `scope` parameter is present and every scope is one of `openid`, `email`, `profile`, `https://www.googleapis.com/auth/userinfo.email`, `https://www.googleapis.com/auth/userinfo.profile`. Otherwise it is refused: a missing scope list, a `request_uri` in its place, or a POST whose body holds the parameters.

*Changed in implementation:* paths under `/signin/oauth/` without a `scope` parameter are allowed. They are Google's own pages further along a flow (the account chooser and consent, carrying Google's opaque state, not the scopes), and requiring a scope there would very likely refuse the consent step of an identity-only sign-in, which is beyond what the proposal takes away; task 1.1 should confirm. The wider-scope case they could let through, a site's server redirecting to the authorisation page, is caught at the redirect's hop instead (decision 3).

*Why refuse what cannot be read:* allowing it would make the check optional for a hostile site. The cost is that a site with an unusual flow needs a hand-off sign-in or the whole-account switch; the tool result says so.

### 5. One new setting, for identity provider sites only

`whole_account`, a boolean stored like `may_checkout`, with `Sessions.set_whole_account(site, on)`:

- refuses a site that is not an identity provider;
- refuses `on` when the site is not kept;
- is cleared by `set_keep_signed_in(site, False)`, `forget` and `forget_all`.

`initial_state()` grows a third result: the set of loaded identity provider sites that are limited. `SiteSetting` gets the field so the page can show it. Absent means off, so settings written before this change read as limited with no migration.

*Naming on the page:* "Agents may use the whole Google account (Gmail, Drive, account settings)".

### 6. The page: one warning, two confirm steps

`site_save` keeps its confirm step for keeping `google.com`, with new text, and gains the same step for turning `whole_account` on (a second hidden field, for example `confirm_whole_account`). Turning either off needs no confirmation.

Text when keeping `google.com`:

> Keeping google.com signed in lets every agent of this stack sign in as you to sites that offer "Sign in with Google", without asking you or the vault. Agents can open only Google's sign-in pages with it. Your Gmail, Drive and account settings stay closed unless you also turn on "Agents may use the whole Google account". Nothing is saved until you confirm.

Text when permitting the whole account:

> With the whole account, every agent of this stack can open your Gmail, Drive and Google account settings in the browser, as you, without asking you or the vault. The limits you set for Lettuce's Google connection (such as allowed recipients) do not apply in the browser. Nothing is saved until you confirm.

The row of `google.com` shows the switch only while the site is kept; other rows never show it. The page stays without new script.

### 7. Reporting

- **Agent:** a refused navigation returns the existing kind of `BrowserError` through `_refuse`, and a refused frame adds one tab note per host (an image, script or beacon is aborted and audited without a note): "the kept Google sign-in is limited to sign-in pages; the person can permit the whole account on the browser's Sites page". The note names no setting an agent could change.
- **Audit:** `audit.record("identity_provider_limited", task, host=..., reason="host"|"scope"|"landing")`, at most once per host and reason per task, so a page that retries does not fill the log. Never the path's query, a cookie or a token. `task_started` gains `limited_sites` beside `kept_sites`.

### 8. Existing stacks become limited on upgrade

A stack that keeps `google.com` today has no `whole_account` key, so its next task is limited. No migration sets the switch on.

*Why:* the person confirmed the old warning, which did not mention Gmail or Drive. Carrying that consent over to the whole account would assume a choice they were never shown. The release notes name the change and the switch.

*Alternative considered:* set `whole_account` on for stacks that already keep `google.com`. Rejected for the reason above; it would also leave the stacks most at risk unchanged.

## Risks / Trade-offs

- **An agent in a limited task cannot use Google Search, Maps or other `google.com` pages** → the tool result says why; the person permits the whole account, or does not keep `google.com`. A finer list (search allowed, mail refused) is possible later but each allowed host is signed in as the person.
- **A site's sign-in needs a `google.com` path that is not on the list** → task 1.1 checks a real flow; the refusal is audited with the host, so a missing path is found from the log.
- **The limit covers `google.com` only** → Google's services on other domains (for example YouTube) sign in through `accounts.google.com` and are reached as the person, like any site with "Sign in with Google". The guide says so.
- **The scope check breaks sites that ask for more than identity at sign-in** → intended; the person signs in by hand during a hand-off for that task, or permits the whole account.
- **Routing adds a round trip per request in limited tasks** → only tasks that loaded the kept identity provider state pay it.
- **Routing changes how some requests behave (cache, timing)** → covered by the acceptance case; other tasks are untouched.
- **A page learns that Google requests fail** → accepted; it learns nothing about the account.
- **People read "sign-in pages only" as "agents cannot act as me"** → both texts say agents sign in as the person to other sites.

## Migration Plan

No data migration. On upgrade, a kept `google.com` becomes limited; the person turns on the new switch to get the earlier behaviour. To go back: turn the switch on, which removes both limits for new tasks. The release's highlights name this as a behaviour change.

## Open Questions

- Does the pinned Playwright call the route for every hop of a redirect? Answered by task 1.2: no, Playwright 1.65 routes only a redirect chain's first URL; the landing check and the redirect-hop check (decision 3) cover the rest.
- Is `apis.google.com/js/` needed by sites that still use the older button script? Allowed provisionally; to confirm in task 1.1.
