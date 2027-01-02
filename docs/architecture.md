# How it works

What lollo-rozzo runs for each person, what reaches it from the internet, and where each person's data lives. This page is for whoever installs and runs it. The internals (networks, mounts, which service calls which, and the checks that keep them so) are in [ARCHITECTURE.md](../ARCHITECTURE.md).

## One stack per person
Lettuce is single-user: agents in one stack can read each other's memory and tokens. So lollo-rozzo gives every person a stack of their own: a separate Docker Compose project (`lollo-<name>`), with its own Cloudflare Tunnel, its own Cloudflare Access applications and its own data directory. Nobody can reach another person's stack. The one exception is the document tools' Gotenberg, a single converter on the network of every stack with the `lollo-doc-tools` profile ([its caveat](doc-tools.md#security-model)). **Cloudflare authenticates the people; Docker separates the assistants.** Upstream Lettuce needs no multi-user code for this.

- **No open ports.** `cloudflared` connects outbound, so the host can run behind NAT, and its firewall can stay closed except for SSH. Every published port is removed.
- **Defence in depth.** Each stack is checked three times:
  - The Access policy admits only that stack's people.
  - The Lettuce BFF verifies the Access JWT against that application's own AUD tag, so a token minted for another stack is rejected.
  - `ALLOWED_USERS` must also match. `lolloctl users` updates the policy and `ALLOWED_USERS` together, because upstream says they must be kept in sync.
- **One line per person.** A line in `stacks.conf` and `lolloctl apply` (or `lolloctl add <name> <email>`) create the Access policy and applications, the tunnel and its routing, and the DNS records through the Cloudflare API, then start the stack.
- **Docker is all the host needs.** `lolloctl` runs from a published image, through a wrapper pinned to its digest; the stacks pull published images too, but for the document tools and the code editor's shell, which are built on the host ([operations.md](operations.md#installing-and-upgrading)).
- **Checked before every start.** `lolloctl up` (and every command that starts a stack) refuses a stack whose isolation or hardening has been weakened, and says which rule it broke. A container Docker restarts on its own (after a reboot or a daemon restart) is not checked again until the next `up`.

Within one stack there is no such separation: agents run as root in the same container and can read everything else in that stack, including its provider keys. The vault is the exception (see [vault.md](vault.md#security-model)).

## Addresses per stack
| Address | What is there | Who may sign in |
|---|---|---|
| `https://<name>.<your-domain>` | Lettuce: the web app (a PWA) and the agents | the stack's people, through Lettuce's Access application |
| `https://<name>-lollo.<your-domain>` | the lollo pages that are on: a landing page at `/`, the vault at `/vault/`, Gmail triggers at `/gmail-triggers/`, News Radar at `/news-radar/`, the code editor at `/code-server/`, Outlook at `/outlook/`, the browser at `/browser/`, Mini Apps' owner pages at `/mini-apps/`, and, with the vault, the browser, Gmail triggers, News Radar or Mini Apps, the Notifications page at `/notifications/` | the same people, through the lollo's own Access application |
| `https://<name>-apps.<your-domain>` | with Mini Apps on: the apps agents wrote for the stack's people, each in a sandbox inside our page, and the start page at `/` | anyone with a Google account, or any email address with Cloudflare's one-time PIN, through a third Access application; Mini Apps then shows each person only the apps the stack's people shared with that exact address, and lets them ask for access ([mini-apps.md](mini-apps.md#security-model)) |

Lettuce's and the lollo's Access applications share the stack's one Access policy, so `lolloctl users` changes who may sign in to both; the apps address has an open policy of its own, and nothing else accepts its sign-in. The lollo pages accept only the lollo's sign-in, never Lettuce's, which agents could catch inside their own container. Anything else on the lollo address gets a 404. When that name is already taken in the zone, `add` picks a numbered one (`-lollo-2` to `-lollo-9`); `lolloctl list` shows each stack's addresses.

## What runs in each stack
One stack with every lollo profile on, its networks and volumes, and how they reach each other (`channel-gateway`, the messaging channels, is left out):

![One stack with every lollo profile on: its containers, networks, volumes and routes](diagrams/lollo-rozzo-overview.svg)

An interactive version, [lollo-rozzo-overview.html](diagrams/lollo-rozzo-overview.html), opens in a browser from a clone of this repo.

| Service | What it does | On with |
|---|---|---|
| `cloudflared` | connects the stack to Cloudflare, outbound only | `cloudflared` (required) |
| `app-server` | letta-code: the agents, their shell and tools, memory and workspaces | always |
| `bff` | Lettuce's web app and its server, the only connection to the agents | always |
| `channel-gateway` | the messaging channels: Telegram, Slack, WhatsApp | `telegram`, `slack`, `whatsapp` |
| `searxng`, `ddg-mcp` | web search and the page reader for the agents | `search` |
| `google-mcp` | Gmail, Calendar, Tasks and Contacts for the agents | `google` |
| `landing` | the lollo's landing page | any of `lollo-vault`, `lollo-gmail-triggers`, `lollo-news-radar`, `lollo-code-server`, `lollo-outlook`, `lollo-browser` |
| `lollo-vault` | the vault | `lollo-vault` |
| `lollo-gmail-triggers` | Gmail triggers | `lollo-gmail-triggers` |
| `lollo-news-radar` | News Radar | `lollo-news-radar` |
| `lollo-outlook` | one Outlook mailbox for the agents, under the person's policy, and, once the person turns it on, the SharePoint sites they list and their Teams chats (one with people from outside the organization only if they allow it), read only but for messages to the person themselves in Teams, once they allow those, and their Planner plans, as far as the level they set | `lollo-outlook` |
| `lollo-outlook-signin` | the browser where the person signs in to Outlook, shown on the Outlook page; Chromium runs in it only during a sign-in or a renewal, and its only way out is `lollo-outlook` | `lollo-outlook` |
| `lollo-mini-apps` | Mini Apps: the apps on the apps address, their owners' pages under `/mini-apps/` on the lollo address | `lollo-mini-apps` |
| `lollo-pipelock` | the agents' egress proxy, their only way out | `lollo-pipelock` |
| `lollo-code-server`, `lollo-code-server-editor`, `lollo-code-server-exec` | the code editor's gate, the editor, and the shell its terminals run in | `lollo-code-server` |
| `lollo-browser`, `lollo-browser-engine` | the agents' browser: the tools agents use and your page at `/browser/`, and the engine, where Chromium loads pages on a network whose only way out is its own pipelock (`lollo-browser-pipelock`) | `lollo-browser` (needs `lollo-pipelock`) |
| `lollo-notifications` | the lollo's notifications: it sends the vault's, the browser's, Gmail triggers' and News Radar's to every device enrolled on its page at `/notifications/`, and is the only service with the lollo's push key ([notifications.md](notifications.md)) | `lollo-vault`, `lollo-browser`, `lollo-gmail-triggers` or `lollo-news-radar` (none of its own) |
| `lollo-mail-screen` | the mail screen: once a person turns screening on, Gmail triggers asks it about each email arriving in the inbox, and Outlook about each email and invitation an agent lists or reads, and each part of a SharePoint page it reads: whether it tries to steer an assistant or trick the reader, and gets back a level and reason codes, never text from the email. It sends the email to the model the admin chose (any OpenAI-compatible endpoint, or a model server on the host), never through pipelock, and keeps nothing. It has no page and no address. Detection, not a boundary ([gmail-triggers.md](gmail-triggers.md#security-model), [outlook.md](outlook.md#security-model)) | `lollo-gmail-triggers`, `lollo-outlook` (none of its own) |
| `gotenberg` | document conversions, **one per host** for every stack with the profile (Compose project `lollo_shared`); it runs while one stack has it | `lollo-doc-tools` |

Every service runs with `no-new-privileges` and a memory cap. The memory caps are 8 GiB for each app-server and for the code editor's shell, 2 GiB for the editor, for Gotenberg and for the browser's engine, 1 GiB for upstream's other services and Outlook's sign-in browser, 512 MiB for the vault, pipelock and `lollo-browser`, 384 MiB for News Radar and Mini Apps, 256 MiB for cloudflared, Gmail triggers, Outlook, the mail screen and the code editor's gate, and 128 MiB for the landing page and the notifications service. These are caps, not reservations; measure idle use with `docker stats`. The lollo's services, pipelock, the browser's engine, Outlook's sign-in browser, and the code editor's gate and editor also run read-only with every capability dropped; the engine and the sign-in browser keep Chromium's own sandbox on, which needs a seccomp profile of ours and, on the host, unprivileged user namespaces. The code editor's shell is the exception: it is as strong as an agent, so it keeps Docker's default capabilities except `NET_RAW`, and a writable root. Each stack runs its own profile list, or the default, so a stack runs (and its memory holds) only the services its people use; the app-server's image is the same whatever the profiles.

## Where the data lives
Paths are in the data directory: `~/lollo-rozzo` for a release install, `data/` in a clone ([operations.md](operations.md#files-on-the-host)).

| Data | Where | `backup` | Deleted by |
|---|---|---|---|
| agents, conversations, memory, provider keys | `stacks/<name>/state/letta-data` | yes | `remove --purge` |
| settings, schedules, transcripts, Claude Code/Codex/gh logins, skills from Settings | `stacks/<name>/state/letta-home` | yes | `remove --purge` |
| the agents' workspaces | `stacks/<name>/state/workspaces` | yes | `remove --purge` |
| the tools agents installed | `stacks/<name>/state/tools` | yes, unless `--no-tools` | `remove --purge` |
| background commands' output, subagent runs' logs (Runs -> subagent runs), agents' temporary files | `stacks/<name>/state/task-logs` | no | Lettuce, a run's folder after 14 days; `remove --purge` |
| conversations deleted in Lettuce, waiting to be removed | `stacks/<name>/state/purge-queue` | yes | the app-server's next start |
| a linked WhatsApp device's keys | `stacks/<name>/state/whatsapp-auth` | no | `remove --purge` |
| Gmail trigger rules | `stacks/<name>/state/lollo` | yes | `remove --purge` |
| the stack's secrets and Cloudflare ids | `stacks/<name>/stack.env` | yes | `remove --purge` |
| the installation's settings and cached Cloudflare ids | `config.env` | yes, in every stack's backup | never |
| the vault, encrypted | Docker volume `lollo-<name>_vault-data` | yes, whenever it exists | `remove` |
| pipelock's receipts and signing key | Docker volume `lollo-<name>_pipelock-data` | yes, whenever it exists | `remove` |
| the browser's pipelock's receipts and signing key | Docker volume `lollo-<name>_browser-pipelock-data` | yes, whenever it exists | `remove` |
| monitors, their sources and what they found | Docker volume `lollo-<name>_news-radar-data` | yes, whenever it exists | `remove` |
| the Outlook connection (the token and Microsoft's cookies, sealed; SharePoint's cookies, and the Graph token of Teams and Planner, while they are on), its policy, the allowed sign-in hosts, and screening's settings and withheld items | Docker volume `lollo-<name>_outlook-data` | no; the person signs in again | `remove` |
| Mini Apps: apps, versions, their data, sharing, access requests and data copies | Docker volume `lollo-<name>_mini-apps-data` | yes, whenever it exists | `remove` |
| the browser's kept sign-ins, per-site settings and audit log (hand-offs live in memory and end with their task) | Docker volume `lollo-<name>_browser-data` | no, on purpose: it holds live sign-ins; after a restore, people sign in to those sites and set the browser up again | `remove` |
| the devices enrolled for the lollo's notifications | Docker volume `lollo-<name>_notifications-data` | yes, whenever it exists, so they keep getting notifications after a restore | `remove` |
| Lettuce's Google client and tokens | Docker volumes `lollo-<name>_google-policy`, `lollo-<name>_google-creds` | only with `--with-google` | `remove` |
| Lettuce's push subscriptions, pinned-agent lists, avatars, and the tokens and headers entered for http MCP servers in Settings -> MCP servers | Docker volume `lollo-<name>_bff-data` | no; after a restore, people turn Lettuce's notifications on again and enter those tokens again | `remove` |
| the code editor's settings | Docker volume `lollo-<name>_code-server-data` | no; nothing in it is needed to restore a stack | `remove` |
| the document tools | Docker volume `lollo-doc-tools-<hash>`, one per host | no; rebuilt from this repo | turning `lollo-doc-tools` off |

`remove` deletes the stack's Docker volumes with it, and keeps `stacks/<name>/` (its `stack.env` and `state/`) unless `--purge`. Backups, `restore` and moving to another host: [operations.md](operations.md#backups).

## Limits and caveats
- **Version pinning.** Lettuce is compiled against one exact letta-code release and pins the server image to it. Move between upstream tags only with `lolloctl upgrade <tag>`.
- **Shared app-server image.** All stacks share one app-server image, which does not depend on the profiles; if a Lettuce upgrade ever made it depend on them again, stacks with different lists could not share it (the upgrade checklist checks this).
- **Agent web apps.** Upstream's agent-served apps on ports 3000-3099 are not exposed: they are unauthenticated, and one host cannot publish the same range twice.
- **Data on disk.** A stack's data is only as private as the host. Whoever has root on it can read every stack.

Each feature's own guarantees and limits are in its guide: [vault](vault.md#security-model), [Gmail triggers](gmail-triggers.md#security-model), [News Radar](news-radar.md#security-model), [Mini Apps](mini-apps.md#security-model), [code editor](code-server.md#security-model), [Outlook](outlook.md#security-model), [browser](browser.md#security-model), [document tools](doc-tools.md#security-model), [egress proxy](egress-firewall.md#what-it-does-not-do). [operations.md](operations.md#security-notes) has the operator's security notes.

## Glossary
| Term | Meaning |
|---|---|
| Letta, letta-code | [Letta](https://www.letta.com/) agents keep their own memory across conversations. letta-code is the server that runs them, with their shell and tools. |
| Lettuce | The web app (a PWA, installable on a phone) for talking to Letta agents. Single-user; lollo-rozzo runs one per person. |
| stack | One person's copy of everything: a Docker Compose project `lollo-<name>` with its own data, tunnel and sign-in. |
| app-server | The container that runs letta-code: the agents, their shell, memory and workspaces. Agents are root in it. |
| BFF | "Backend for frontend": Lettuce's own server, which serves the web app, checks the sign-in and holds the only connection to the agents. |
| profile | An optional feature (for example `search`, `google`, `lollo-vault`). `config.env`'s `PROFILES` is the default list; a stack can have its own in `stacks.conf`, and every list holds `REQUIRED_PROFILES`, the host minimum. |
| lollo, lollo pages | lollo-rozzo's own extras with a page of their own (the vault, Gmail triggers, News Radar, the code editor, Outlook, Mini Apps' owner pages), on each stack's second address, `<name>-lollo.<domain>`. Mini Apps runs its apps on a third, `<name>-apps.<domain>`. |
| sidecar | A small extra container next to the app-server, such as the vault or `google-mcp`, which agents use but which is not part of their container. |
| MCP | Model Context Protocol: how agents call tools that run outside their own code, such as the vault or the document tools. Listed in Lettuce under **Settings -> MCP**. |
| Cloudflare Tunnel | An outbound connection from the stack's `cloudflared` to Cloudflare, which carries the stack's traffic, so the host opens no port. |
| Access application | Cloudflare's sign-in in front of an address. Each stack has two, one per address, both admitting the same people. |
