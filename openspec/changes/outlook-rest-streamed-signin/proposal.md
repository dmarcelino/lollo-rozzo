# Proposal

## Why

The Outlook sidecar gets a Microsoft Graph token by redeeming the refresh token the Outlook web app holds (FOCI), which a bookmarklet hands over. That way in depends on how the web app caches its session and on the tenant accepting the redemption, and it has proved fragile. `outlook-access` (MIT, `weirdapps/outlook-access`) reaches the same mailbox differently: a real browser signs in, the tool takes the bearer token Outlook web itself sends, and it calls the Outlook REST v2.0 API at `outlook.office.com` with that token. This change moves the sidecar to that approach, with the browser streamed to the person's page.

Microsoft announced the retirement of Outlook REST v2.0 for 31 March 2024. `outlook-access` records live use well after that, so the person has decided to rely on it without a probe and without a Graph fallback: if Microsoft turns the endpoint off, Outlook stops working.

## What Changes

- **BREAKING: Outlook REST v2.0 replaces Microsoft Graph.** The sidecar calls `https://outlook.office.com/api/v2.0` with the bearer token Outlook web uses, as `outlook-access` does. Graph, the FOCI redemption, the connect bookmarklet and its tests are removed.
- **BREAKING: the person signs in on `/outlook/`**, in a browser streamed to the page, instead of running a bookmarklet. Existing connections end at the upgrade; the policy, the screening settings and the trusted list stay.
- **A new container, `lollo-outlook-signin`**, runs Chromium's headless shell with its sandbox on, only while a sign-in or a token renewal is in progress. It mounts nothing, its only network is internal and shared with `lollo-outlook`, and its only way out is a proxy in `lollo-outlook` that allows Microsoft's sign-in and Outlook hosts. A company sign-in host is allowed only when the person allows it on the page.
- **The stream** is Chromium's own screencast, relayed by `lollo-outlook` to the page under the lollo page checks and a single-use ticket, as the browser's live view is. The page shows the real address of the page being streamed.
- **The sign-in is kept and renewed unattended.** `lollo-outlook` keeps the browser's Microsoft cookies with the token, sealed with `OUTLOOK_SECRET`, never backed up, deleted on Disconnect. When a tool call finds the token near its end, the sidecar starts the browser, restores the cookies, takes the new token and stops the browser. When that fails, tools ask the person to sign in again.
- **Tools, levels, allowed recipients and screening keep their behaviour.** The client converts v2.0's field names at its edge. The sender check reads the message's full transport headers. The tasks tools use v2.0's Outlook tasks instead of Microsoft To Do.
- **The stored credential is wider than before:** the cookies can sign in to other Microsoft 365 apps as the person. Docs say so, and say that sealing stops copying from the volume, not an admin who holds both the volume and `stack.env`.

## Capabilities

### New Capabilities
- `outlook/connection`: how the person connects a mailbox and keeps it connected: the streamed sign-in, the token and cookies kept sealed, unattended renewal, disconnecting, and where the token may go.
- `outlook/sign-in-browser`: the container that runs the sign-in browser: its sandbox, its lifetime, what it holds, its one way out, and the stream's checks.

### Modified Capabilities
None. `outlook/readable-text` and `outlook/mail-screening` are added by `screen-outlook-mail`, which is not yet archived; their requirements hold unchanged over v2.0, and none of them names Graph.

## Impact

- **Code:**
  - `outlook/`: a new client (`outlook_client.py`), the session (`tokens.py`) for a captured token and cookies, sign-in and renewal over Chromium's DevTools protocol, the CONNECT proxy, a guard against the sign-in network, the page's sign-in view and script; `bookmarklet.py`, `static/app.js`'s handover and `tests/bookmarklet.test.mjs` go. The gate's and the tools' field names stay; tasks map to v2.0.
  - `outlook/signin/`: the new image (headless shell, a small supervisor in Python, the sandbox checks).
  - `compose/outlook.yml`, `lib/common.sh` (`check_outlook`, a new secret), `lib/README.md`, `release/images`, `tests/run.sh`, `tests/run-sidecar.sh`, `.github/workflows/ci.yml`.
- **Dependencies:** a WebSocket client and server in the sidecar (`websockets`); Chromium's headless shell from Debian; nothing from `outlook-access` at run time. Code ported from it keeps its MIT notice.
- **Operations:** the first `up` makes `OUTLOOK_SIGNIN_SECRET`, starts `lollo-outlook-signin` and recreates `lollo-outlook`. People sign in once on `/outlook/`. The new image is published like the others.
- **Security:** the credential on `outlook-data` can open more than mail; it is sealed as before, kept out of backups and deleted on Disconnect. Microsoft content is rendered in the container during sign-in and renewal only.
- **Docs:** `docs/outlook.md`, `outlook/README.md`, `outlook/DESIGN.md`, `compose/README.md`, `lib/README.md`, ARCHITECTURE.md, `docs/architecture.md`, the Outlook lines of AGENTS.md (the tool and the "never claim more" directive), and the `outlook-flow`, `outlook-architecture` and `lollo-rozzo-overview` diagrams.
- **Out of scope:**
  - A Graph fallback, or detecting which API a tenant allows.
  - Notices to the person's devices when a renewal fails.
  - Attachments from SharePoint links, signatures and other `outlook-access` features the tools don't have today.
  - Sharing the agents' browser (`lollo-browser`) with the sign-in.
