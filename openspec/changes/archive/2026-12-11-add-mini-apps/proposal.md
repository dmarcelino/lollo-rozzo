# Proposal

## Why

Today an agent can talk, write files and fill in forms, but it cannot leave the person a tool to use on their own: a shopping list the household ticks off, a budget with charts, a holiday plan several people edit. Mini Apps let a person ask their agent for such a tool in plain words, then use it, and share it, without sending the agent another message. The app and its data outlive the conversation and keep working while the agent is idle or the model is unavailable.

The code is written by an agent, which can be prompt-injected, and the data may come from people outside the stack. So the feature is only acceptable if apps run as untrusted code, apart from everything else the stack holds, and if the person, not the agent, decides who sees what.

## What Changes

- **A new optional profile, `lollo-mini-apps`,** with one service, `lollo-mini-apps`, and one volume, `mini-apps-data`, which `backup` copies and `restore` puts back.
- **A third host per stack, `<name>-apps.<domain>`,** with an Access application of its own (`CF_APPS_AUD`) whose policy lets in anyone who signs in with Google. `add` and `profiles` create it, and `remove` deletes it, as they do the lollo host. The service decides, per app, who may open it, from grants the owner sets. The owner is the stack's person (`ALLOWED_USERS`).
- **Apps run as untrusted code.** Each version is one HTML file, served in a sandboxed frame with an opaque origin and a policy that allows no network, no forms to elsewhere, no navigation away and no pop-ups; scripts come only from the file itself and the libraries the service inlines into it (Preact with htm, and Chart.js), pinned in the image. A page of ours, the shell, frames the app, says who made it and which version it is, and relays the app's storage calls.
- **Persistent data in two scopes:** `shared` (every person with access reads it; editors and the owner write it) and `mine` (private to each signed-in person, the owner included). Records carry a revision; a write on an old revision fails.
- **Versions.** Every save by the agent is a new version, live at once for the owner. People the app is shared with keep the published version until the owner publishes the new one on the apps page. A version may declare migration steps (rename, set a default, map values, drop), which the service applies to all the app's data, after a snapshot, when the version goes live; the publish page lists them in plain words. Restoring an old version keeps the data when its shape is unchanged, and otherwise puts back the matching snapshot after a warning, keeping today's data as a snapshot first.
- **Sharing** by email, as viewer or editor, set and revoked only by the owner on the apps page.
- **Agent tools over MCP** at `http://lollo-mini-apps:8000/mcp`: create an app, save a version, read an app's code, list apps and versions. No tool reads app data or changes sharing, publishing, restoring or deletion.
- **A skill** in `agent-skills/` that teaches the app format and the SDK.
- **The Mini Apps area** at the apps host's root: the owner's apps, and the apps shared with the signed-in person. The landing page links to it.
- **`lolloctl check` rules:** the service accepts only `CF_APPS_AUD`; every other lollo service refuses it; the apps host routes only to this service; the service is hardened like the other sidecars and makes no outbound request.

Not in this change: public read-only apps and public submissions (a `submissions` scope), live sync between open copies, apps calling a model or starting agent turns, apps reaching outside services, notifications from apps, and showing apps inside Lettuce's chat (Lettuce has no seam for it; MCP Apps support would be an upstream change).

## Capabilities

### New Capabilities

- `mini-apps/isolation`: how an app's code is contained: the separate host and audience, the sandboxed frame and its policy, the shell, the vendored libraries, the service's network, hardening and the checks that refuse a stack that loosens any of it.
- `mini-apps/sharing`: who may reach an app and what each may do: owner, editor, viewer, grants by email, the Mini Apps area, and which actions only the owner may take on the page.
- `mini-apps/data`: the storage API apps use: the `shared` and `mine` scopes, records and revisions, limits, export, backup and deletion.
- `mini-apps/versions`: version history, the owner's draft versus the published version, declared migration steps and snapshots, and restore.
- `mini-apps/agent-tools`: what agents can do through MCP and the skill, and what they cannot: no data, no sharing, no publishing, no deletion.

### Modified Capabilities

- `lollo-services/request-limits`: the list of lollo services that cap request bodies gains `lollo-mini-apps`.

## Impact

- **Code:** a new `mini-apps/` folder (service, shell, SDK, vendored libraries, tests, README with Rules, `AGENTS.md` and `CLAUDE.md` pointers); `compose/mini-apps.yml`; `lib/` for the third host, its Access application (`cf_app_body`), its tunnel routes, `check_stack` rules and `PROFILE_ROUTES`; `landing/` for the link; `agent-skills/` for the skill; `backup/` for the volume; `lollo-common/` for an `Authenticator` that admits any signed-in email for this one service.
- **Tests:** `tests/run.sh` for the new `check_*` rules, the host's creation and removal order, and backup; `tests/run-sidecar.sh mini-apps` with a CI job in `ci-passed`'s `needs`; a browser-level check of the sandbox's policy.
- **Docs:** `docs/mini-apps.md` ("Using it", "Running it", "Security model", which says plainly that the browser cannot cut every channel, WebRTC among them), `docs/cloudflare-setup.md` and `docs/operations.md` for the third host, the README's extras table, ARCHITECTURE.md, docs/architecture.md and the `lollo-rozzo-overview` diagram, and every hand-kept list of lollo page profiles.
- **Releases:** a new published image, `lollo-mini-apps`, in `release/images`.
- **Cloudflare:** one more hostname and Access application per stack with the profile. Every person who signs in to the apps host may count as a Zero Trust user; to be checked during design.
- **Upstream Lettuce:** untouched. One more `http` entry in the shared MCP list, through `lolloctl mcp`. No new seam beyond the ones News Radar and the browser already rely on (the MCP list entry and the bridge's tool-call time limit).
