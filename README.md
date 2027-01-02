# Lollo Rozzo

Run personal AI agents with memory, that learn and improve over time. Lollo Rozzo comes with batteries included: tools that let your agents do real tasks. Your data stays on your own server.

> Lollo Rozzo stands on the leaves of giants.

Built on [Lettuce](https://github.com/dmarchevsky/lettuce), it gives you [Letta Code](https://github.com/letta-ai/letta-code) agents that have memory, identity and a sense of experience over time. They learn and evolve over long horizons by rewriting their own memory, skills and prompts.

You host it yourself, on one Linux machine or Mac with Docker, for yourself or for several people. Each person gets their own private stack: their agents, a web app that works on phone and desktop, and the extras you turn on. Everyone signs in with Google through Cloudflare Access, and nobody can reach anyone else's stack. One command line tool, `lolloctl`, sets it all up and runs it: who has a stack is one file, and `lolloctl apply` gives each person their own Cloudflare Tunnel, sign-in and DNS records, and starts their stack.

![Each person signs in through Cloudflare to their own stack: Lettuce and their lollo pages](docs/diagrams/lollo-rozzo-at-a-glance.svg)

## What each person gets
- their own agents, on a private Letta agent server, with their own memory, conversations, workspaces and secrets;
- Lettuce, the web app for talking to them (a PWA, installable on a phone), at `https://<name>.<your-domain>`;
- the extras that are on, at their own address, `https://<name>-lollo.<your-domain>/`, behind the same Google sign-in.

Nobody can reach another person's stack; the one piece stacks share, the document tools' converter, is [covered in its guide](docs/doc-tools.md#security-model). **Cloudflare authenticates the people; Docker separates the assistants.** The host publishes no ports: each stack's `cloudflared` connects outbound. [How it works](docs/architecture.md) explains the design, the two addresses, what runs and where the data lives, and its [glossary](docs/architecture.md#glossary) explains the terms these docs use.

## Batteries included
Each extra is a Compose profile whose name starts with `lollo-`. `config.env`'s `PROFILES` is the default list, and a stack can have its own: `lolloctl profiles <list>` sets the default for every stack that follows it, and `lolloctl profiles <name> <list>` gives one stack its own list, so an extra runs only where someone needs it. A new install starts with the vault and the egress proxy (`lollo-vault`, `lollo-pipelock`) on; the other extras are added with `lolloctl profiles`.

| Profile | What each person gets | Guide |
|---|---|---|
| `lollo-vault` | An encrypted vault with Bitwarden's item types (logins, cards, identities, notes, SSH keys), importable from a Bitwarden export. Agents ask for a secret over MCP, and the person approves each request on the vault's page or by push notification, unless they let an everyday detail (an address, a note) be used without asking. Agents fill values in with placeholders, so they don't reach the AI provider. | [Vault](docs/vault.md) |
| `lollo-gmail-triggers` | Rules such as "when an email arrives in label X, ask agent Y to do Z". Lollo Rozzo polls Gmail read-only and starts each agent through Lettuce's own scheduler. Needs `google`. | [Gmail triggers](docs/gmail-triggers.md) |
| `lollo-news-radar` | Ask an agent to keep an eye on something (films, concerts, events, news on a topic) and report on a schedule. A small service checks the sources without a model; the agent reports only when something is new. | [News Radar](docs/news-radar.md) |
| `lollo-mini-apps` | Ask an agent for a small app (a shopping list, a budget with charts, a trip planner) that you open at its own address and use without the agent. Its data is kept, you can share it with anyone by Google account, and the app runs as untrusted code in a sandbox on a host of its own. | [Mini Apps](docs/mini-apps.md) |
| `lollo-code-server` | VS Code in the browser on the agents' workspaces. Its terminals run in a separate container that has the agents' tools and is no stronger than an agent. | [Code editor](docs/code-server.md) |
| `lollo-outlook` | One Outlook mailbox (mail, calendar, tasks, and read-only shared mailboxes) for agents, under a policy the person sets: what agents may do with mail, events and tasks, and whom they may write to. Read-only access to the SharePoint sites the person lists and to their Teams chats (one with people from outside the organization only if they allow it), messages from agents to the person in their own Teams chat, and access to their Microsoft Planner plans as far as the level they set, all off until they turn them on. The person signs in to Outlook on their page, in a browser that runs on the server; no app registration or admin consent. | [Outlook](docs/outlook.md) |
| `lollo-pipelock` | The agents' only way out: an egress proxy that everything leaving the agents' container goes through (model calls and SSH included). It checks where each connection goes, scans pages fetched through it and signs a receipt for every decision. It sees hosts, not content, and lets any public site through. | [Egress proxy](docs/egress-firewall.md) |
| `lollo-browser` | A real browser the agents drive to sign in, fill in forms and carts and get orders ready. The person watches it live, takes over a tab when a CAPTCHA or a payment needs them, answers hand-offs, and chooses per site which sign-ins are kept and where agents may finish a checkout; until then an agent's "Place order" comes back to them. Needs `lollo-pipelock`. | [Browser](docs/browser.md) |
| `lollo-doc-tools` | Office and PDF tools as MCP servers: create, edit and convert Word, PowerPoint, Excel and PDF files in the agents' workspaces. | [Document tools](docs/doc-tools.md) |

With any of the vault, Gmail triggers, News Radar, the code editor, Outlook or the browser on, the lollo address has a landing page linking to the pages that are on. With the vault, the browser, Gmail triggers or News Radar on, it also has a Notifications page, where each person turns the lollo's notifications on once per device ([Notifications](docs/notifications.md)). Lettuce's own profiles add more: web search (`search`) and Gmail, Calendar, Tasks and Contacts for the agents (`google`); `cloudflared` is required. They are described in Lettuce's `docs/CONFIGURATION.md`, and summarised in [operations.md](docs/operations.md#optional-features).

## Requirements
- A Linux host (`amd64` or `arm64`) with Docker Engine 25.0.5 or later (26.0.0 or later is best; with an older engine, agents behind `lollo-pipelock` may reach outside DNS, CVE-2024-29018, and `lolloctl` warns), or a Mac with Colima, Docker Desktop or OrbStack and bash 4 or later (`brew install bash`; [macOS notes](docs/operations.md#running-on-macos)). That is all it needs: `lolloctl` runs from its own image, which brings Docker Compose and every other tool. The document tools (`lollo-doc-tools`) need an `amd64` host, so not an Apple silicon Mac.
- A domain whose DNS is on Cloudflare. The free plan is enough.
- Cloudflare Zero Trust. The free plan covers up to 50 users; Cloudflare asks for payment details even for it, and charges nothing.
- A Google Cloud OAuth client for the Google login method (free).
- An account with a model provider for each person (Anthropic, OpenAI and others), paid per use: Lollo Rozzo runs the agents, the provider runs the model, and sees what the agents send it.
- RAM for every stack you run. Each app-server is capped at 8 GiB, Lettuce's other services at 1 GiB and cloudflared at 256 MiB (`compose/hardening.yml`); the lollo's services at 128 MiB to 512 MiB, the code editor at 2 GiB for the editor plus 8 GiB for its shell, the browser at 2 GiB for its engine plus 512 MiB, and the document tools' Gotenberg, one per host, at 2 GiB ([caps per service](docs/architecture.md#what-runs-in-each-stack)). These are caps, not reservations; measure idle use with `docker stats`.

## Quickstart
1. Do the one-time Cloudflare and Google setup: **[docs/cloudflare-setup.md](docs/cloudflare-setup.md)**. It takes about an hour of work. Moving your domain's DNS to Cloudflare then takes minutes to hours to become active, and up to 48 h; if DNSSEC is on, turning it off first adds 24-48 h. A domain you don't use for anything else avoids the risk of breaking its email.
2. Install `lolloctl`: create its data directory, put the latest release's `lolloctl` in its `bin/` and check it against the release's `SHA256SUMS`:
   ```bash
   install -d -m 700 ~/lollo-rozzo ~/lollo-rozzo/bin
   curl -fsSL -o ~/lollo-rozzo/bin/lolloctl https://github.com/dmarcelino/lollo-rozzo/releases/latest/download/lolloctl
   (cd ~/lollo-rozzo/bin && curl -fsSL https://github.com/dmarcelino/lollo-rozzo/releases/latest/download/SHA256SUMS | grep ' lolloctl$' | sha256sum -c)   # macOS: shasum -a 256 -c
   chmod 755 ~/lollo-rozzo/bin/lolloctl
   mkdir -p ~/.local/bin && ln -s ~/lollo-rozzo/bin/lolloctl ~/.local/bin/lolloctl   # or another directory on your PATH
   ```
   The data directory can be anywhere you own; `~/lollo-rozzo` works on Linux and macOS without sudo. On Linux with an encrypted home that unlocks only at login, put it elsewhere, such as `/srv/lollo-rozzo` ([why](docs/operations.md#files-on-the-host)). To install a given release instead, replace `latest/download` with `download/vX.Y.Z`. To check where the file comes from, with the `gh` CLI: `gh attestation verify ~/lollo-rozzo/bin/lolloctl --repo dmarcelino/lollo-rozzo`. [docs/operations.md](docs/operations.md#installing-and-upgrading) says more.
3. Configure and start:
   ```bash
   lolloctl init                   # creates ~/lollo-rozzo/config.env from the example; edit it
   $EDITOR ~/lollo-rozzo/config.env   # set DOMAIN, PUSH_CONTACT_EMAIL (required), TZ and PROFILES
   lolloctl init                   # checks the Cloudflare setup step by step, downloads Lettuce, caches ids
   $EDITOR ~/lollo-rozzo/stacks.conf  # one line per person: alfred alfred@gmail.com
   lolloctl apply                  # shows the plan, then creates and starts every stack
   ```
   The example's `PROFILES=cloudflared,google,search,codex,claude,lollo-vault,lollo-pipelock` is Lettuce's suggested list plus each person's vault and the agents' egress proxy, which records where agents connect and refuses private addresses (it does not stop data going to a public site). So list a model server or SSH target on your LAN in `PIPELOCK_DIRECT` first, and set `PIPELOCK_HOST=yes` for a model server on this host ([egress proxy](docs/egress-firewall.md#turning-it-on)). Add the other [extras](#batteries-included) you want; `telegram`, `slack`, `whatsapp` and `pi` cannot run beside `lollo-pipelock` yet, so drop it to use them. You can change the list later with `lolloctl profiles`.
4. Each person opens their URL, signs in with Google, and connects a model provider in Lettuce under **Settings -> Providers & models**. One API key per person keeps spending separate. Send them **[docs/user-guide.md](docs/user-guide.md)**.

Developing Lollo Rozzo runs `./lolloctl` from a clone instead, which builds every image itself and keeps its data in the clone's `data/`: [CONTRIBUTING.md](CONTRIBUTING.md).

## Documentation
**Using a stack** (for the people you give one to)
- [Your stack](docs/user-guide.md): addresses, signing in, first steps, what to keep in mind.
- The "Using it" section of each extra: [vault](docs/vault.md#using-it), [Gmail triggers](docs/gmail-triggers.md#using-it), [News Radar](docs/news-radar.md#using-it), [Mini Apps](docs/mini-apps.md#using-it), [code editor](docs/code-server.md#using-it), [Outlook](docs/outlook.md#using-it), [browser](docs/browser.md#using-it), [document tools](docs/doc-tools.md#using-it).

**Installing and running it** (for admins)
- [One-time Cloudflare and Google setup](docs/cloudflare-setup.md): the domain, Zero Trust, Google sign-in and the API token.
- [Operations](docs/operations.md): everyday commands, people, profiles, upgrades, backups, troubleshooting and security notes.
- [How it works](docs/architecture.md): the design, the two addresses per stack, what runs, where the data lives, limits.
- [Running it with your agent](docs/operations.md#running-it-with-your-agent): the guide lolloctl keeps in the data directory for your own coding agent, and what it does and does not protect.
- [After a suspected prompt injection](docs/incident-response.md): inspect a stack with `lolloctl audit`, contain it, clean it, and which secrets to rotate.
- [Google for agents](docs/google-setup.md): Gmail, Calendar, Tasks and Contacts for the agents (`google` profile).
- The guide of each extra, with how to run it and its security model: [vault](docs/vault.md), [Gmail triggers](docs/gmail-triggers.md), [News Radar](docs/news-radar.md), [Mini Apps](docs/mini-apps.md), [code editor](docs/code-server.md), [Outlook](docs/outlook.md), [browser](docs/browser.md), [egress proxy](docs/egress-firewall.md), [document tools](docs/doc-tools.md).

**Developing Lollo Rozzo**
- [CONTRIBUTING.md](CONTRIBUTING.md): where to start, the rules, tests and how the docs are organised.
- [ARCHITECTURE.md](ARCHITECTURE.md): the whole stack's containers, networks, volumes and routes, and a map of the repo.
- Each folder's README ([lib/](lib/README.md), [compose/](compose/README.md), [vault/](vault/README.md), [gmail-triggers/](gmail-triggers/README.md), [news-radar/](news-radar/README.md), [mini-apps/](mini-apps/README.md), [code-server/](code-server/README.md), [outlook/](outlook/README.md), [browser/](browser/README.md), [notifications/](notifications/README.md), [landing/](landing/README.md), [lollo-common/](lollo-common/README.md), [pipelock/](pipelock/README.md), [doc-tools/](doc-tools/README.md), [agent-skills/](agent-skills/README.md), [backup/](backup/README.md), [tests/](tests/README.md)), each with its rules.
- [AGENTS.md](AGENTS.md): the short directives for coding agents, linking to those rules.

## Licence
MIT, for the contents of this repository only. See [LICENSE](LICENSE).
