# Tasks

## 1. The v2.0 client

- [x] 1.1 Rewrite `outlook/src/lollo_outlook/outlook_client.py` for `https://outlook.office.com/api/v2.0` (D1): the bearer, `X-AnchorMailbox` and the Outlook host's cookies on each request, key case converted at the edge, `@odata.*` left alone, next-page links only on the API host over HTTPS, `trust_env=False`. Keep the method names the tools and the gate call. Port from `outlook-access`'s `src/http/outlook-client.ts` with its MIT notice in the module. Verify with pytest against a PascalCase fake API: every method's path, query and headers, a next link to another host refused, and no request ever sent through a proxy.
- [x] 1.2 Map the transport headers (D1): expand `String 0x007D` when headers are asked for, unfold the block into `internetMessageHeaders` in written order. Verify that `tests/test_senders.py`'s cases pass when their headers come as a raw block, that folded lines are joined, and that a message without the property reads as not verified.
- [x] 1.3 Map tasks to v2.0's task folders and tasks (D1): `title`, `wellknownListName`, status values, due dates and bodies. Verify the task tools' tests and the gate's D9 tests against the fake API, and that a non-default folder's tasks lose their titles while screening is on.
- [x] 1.4 Map shared mailboxes (`/users/<address>/`, `X-AnchorMailbox: SMTP:<address>`) and the attachment types to the names `screening.attachment` compares. Verify shared reads, the shared-mailbox refusals and attachment listing with pytest.
- [x] 1.5 Remove Graph and FOCI (D8): `GRAPH_API_BASE`, `GRAPH_SCOPE`, the redemption and its tests. Verify that `grep -rniE "graph\.microsoft|foci|redeem" outlook/src` finds nothing and that `tests/run-sidecar.sh outlook` passes.

## 2. The session

- [x] 2.1 Change `tokens.Session` and `SessionStore` to a captured token, its claims, the anchor, the API host and the cookies (D2), sealed under `lollo-outlook-session-v2`. Keep the connection counter's rule. Verify with pytest: a v1 file reads as disconnected and is deleted, no token, cookie or address is readable in any file under `/data`, a refresh for an old connection is dropped, and canaries never reach the logs.
- [x] 2.2 Make Disconnect delete the token and the cookies, and end a sign-in or renewal in progress. Verify with pytest that after a Disconnect during a fake renewal nothing is stored and tools answer "not connected".

## 3. The sign-in browser image

- [x] 3.1 Create `outlook/signin/` (D3): a Dockerfile on `python:3.14-slim` with `tini`, Debian's `chromium-headless-shell` and fonts, run as a fixed non-root user with `HOME=/tmp`, and its `test` stage. If Debian's package is missing or Microsoft refuses it later, use Playwright's headless shell pinned by version and SHA-256 per architecture. Verify that the image builds on amd64 and arm64, that `ldd` finds every library, and record its size, which must be under 600 MB.
- [x] 3.2 Write the supervisor (D3): one connection at `/<OUTLOOK_SIGNIN_SECRET>`, Chromium started per connection with fixed options over `--remote-debugging-pipe`, killed with its profile deleted when the connection closes or its cap ends, the launcher's sandbox refusals and exit codes ported, the secret never logged. Verify with `outlook/signin/tests/run.sh` under `browser/engine/seccomp.json`: the sandbox on, each refusal, exit 3 under Docker's default profile, a wrong secret refused, no Chromium while idle, the profile gone after a close, and idle memory under 50 MB.
- [x] 3.3 Add a capture test to the image's tests: a local fake Outlook over HTTPS, with a CA trusted only in the `test` stage, whose page and service worker send a bearer to `/api/v2.0/`. Verify that a DevTools client through the supervisor sees both requests' `Authorization` header.
- [x] 3.4 Write `outlook/signin/README.md` with its Files, How it plugs in, Rules and Build and test, an `AGENTS.md` pointer and a `CLAUDE.md` symlink. Verify `node scripts/check-doc-links.mjs`.

## 4. Sign-in, renewal and the proxy in the sidecar

- [x] 4.1 Add the CONNECT proxy on port 8888 and the network guard (D4), ported from `lollo_browser/guard.py`: peers from `outlook-signin` only, port 443 only, the fixed host list and the person's list, names resolved and private addresses refused, hosts and verdicts logged without paths. Refuse `/mcp` and `/outlook/` from that network. Verify with pytest: each refusal, a peer on `agents` refused, an allowed name that resolves to `10.0.0.1` refused, and fail-closed before the network is known.
- [x] 4.2 Write `signin.py` (D5): DevTools over the supervisor's WebSocket, auto-attach to pages, popups and service workers, the token from `Network.requestWillBeSentExtraInfo` on `outlook-access`'s prefixes and `.mcas.ms` forms, claims checked, cookies filtered to the kept hosts. Port the capture rules from `src/auth/browser-capture.ts` with its MIT notice. Verify against a fake DevTools peer: a page request, a service worker request, an `.mcas.ms` request, a token without `oid` refused, and no navigation while a sign-in form is shown.
- [x] 4.3 Add the unattended renewal (D5): the 5-minute window at the call that needs it, the kept cookies set, images, media and fonts refused, a sign-in form or 50 s ending it with "sign in again", one at a time with the sign-in, new token and cookies stored only for the same connection. Verify with pytest: a renewal before a read, two calls sharing one renewal, a sign-in form, a timeout, a call during a sign-in answered at once, and a tool call's total time under the bridge's 120 s with a slow fake.
- [x] 4.4 Keep the refused hosts of the current sign-in in memory, and the person's allowed hosts in `/data/signin-hosts.json`. Verify with pytest that the policy form leaves the file alone and that no MCP tool shows or changes it (extend `test_no_tool_*`).

## 5. The page and the stream

- [x] 5.1 Add the stream (D6): the ticket route, `/outlook/signin/ws` with Access, `Origin` and ticket checks, one viewer, the screencast out with acknowledgements, the closed input set in, popups followed, file choosers, downloads and dialogs refused, the address sent on each navigation, keys and text never logged. Verify with pytest: each check, each input type in and out of range, input after the end, and a typed canary absent from the logs.
- [ ] 5.2 Replace the bookmarklet on the page with "Sign in to Outlook", "Cancel", "Sign in again" and the refused and allowed hosts, and write the stream's script: canvas, pointer, wheel, keys, a hidden text field for phone keyboards, the address above the picture. Remove `bookmarklet.py`, its handover in `static/app.js`, `tests/bookmarklet.test.mjs` and its step in `tests/run-sidecar.sh` (D8). Verify with pytest for the page, and in a browser at phone and desktop width with keyboard only.
- [x] 5.3 Update `outlook/README.md` (Files, How it plugs in, Rules: the token stays in this container, the proxy serves only the sign-in browser, the stream's input set, `backup` does not copy `outlook-data`; Build and test) and its diagram, and add a note at the top of `outlook/DESIGN.md` pointing to this change. Verify `node scripts/check-doc-links.mjs`.

## 6. Wiring

- [x] 6.1 Add `lollo-outlook-signin` and the internal `outlook-signin` network to `compose/outlook.yml`, and put `lollo-outlook` on it with `OUTLOOK_SIGNIN_SECRET` (D7). Verify with `tests/run.sh outlook` that the rendered stack has the service, its one network, its seccomp file and its limits.
- [x] 6.2 Add `ensure_outlook_signin_secret`, and extend `check_outlook` with each rule of the sign-in-browser spec's last requirement and `lollo-outlook`'s three networks. Add a `test_check_*` test per refusal, and the rule to `lib/README.md`. Verify `tests/run.sh test_check_outlook`, `tests/run.sh outlook` and `shellcheck`.
- [x] 6.3 Add `outlook-signin` to `release/images` and the image's tests to `tests/run-sidecar.sh outlook` and CI, and check `ci-passed`'s `needs`. Verify `tests/run.sh test_ci_gate_`, `tests/run.sh test_check_release_images` and `tests/run.sh test_release_mode_names_the_published_images`.
- [ ] 6.4 Update `compose/README.md`, ARCHITECTURE.md, `docs/architecture.md` and the `outlook-architecture` and `lollo-rozzo-overview` diagrams for the new container, network and route. Verify `node scripts/check-doc-links.mjs`.

## 7. The guide and the directives

- [ ] 7.1 Rewrite `docs/outlook.md`'s Using it (signing in on the page, a company sign-in host, "Sign in again"), Running it (the new container and secret, the first `up` after the upgrade, reconnecting once) and Security model (the four points of the connection spec's last requirement, the password through the stream, the proxy's limits), and the `outlook-flow` diagram. Verify that each of the four points is stated and that `node scripts/check-doc-links.mjs` passes.
- [x] 7.2 Update AGENTS.md's Outlook line (the sign-in browser's rules) and the "never claim more" directive (REST v2.0 retired by Microsoft, a server sign-in refusable by a tenant), and CONTRIBUTING.md where it names the Outlook sidecar's rules. Verify that `grep -rni "bookmarklet\|FOCI\|redemption" AGENTS.md CONTRIBUTING.md docs outlook/README.md` finds nothing.

## 8. The whole stack

- [x] 8.1 Run every check in the Build and test sections of `outlook/`, `outlook/signin/`, `lib/`, `compose/`, `release/` and `tests/`, plus the ten suites of `lollo-common/README.md`, `shellcheck`, the doc link check and `openspec validate outlook-rest-streamed-signin --strict`. Verify that all pass, and report any that fail or could not run.
- [ ] 8.2 (Partly done, see design.md, "Results on a real mailbox".) On a `lollito` stack on a separate Colima VM (`tests/local-stack.md`), with the person signing in: the sign-in from the container, the refused hosts (to finalize the proxy's fixed list), a renewal after the token's expiry, a renewal with a cookie removed, each tool against the real API (tasks, a shared mailbox and the transport headers included), and the image's idle memory. Record findings in general terms in `design.md`, with no address, subject or text. If v2.0, the sign-in or the sender check doesn't hold, stop and take it to the person.

## Workflow follow-up

- Archive `screen-outlook-mail` before this change, so `outlook/readable-text` and `outlook/mail-screening` exist in `openspec/specs/` first.
- Then archive this change and check that `openspec/specs/outlook/connection` and `outlook/sign-in-browser` hold its requirements.
