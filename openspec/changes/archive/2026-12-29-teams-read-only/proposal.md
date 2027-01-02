# Proposal

## Why

Much of the context for a task is in Teams chats, and today the person has to paste it. Agents can already read the person's mail and calendar, and SharePoint once `sharepoint-read-only` ships.

The supported way, an app registered with Microsoft, stays the better choice where an admin grants one. This change is for accounts where that isn't available. It registers no app and asks the tenant for no new permission: two open-source projects report that Outlook on the web, which the sidecar's sign-in already opens, holds a Microsoft Graph token that can read chats. That was not measured on our side, so **a probe on a real tenant comes first, and nothing else is built until it passes**.

## What Changes

- The person can connect **Teams: read-only** on the `/outlook/` page. It is off by default. Once connected, agents can read the chats of people inside the organization, with no further approval. The person can keep any chat private.
- Agents get three read-only tools: `teams_list_chats`, `teams_read_chat` and `teams_search_chats`. They cover one-to-one, group and meeting chats.
- **Chats with anyone from outside the organization are closed until the person allows that chat**, and so is a chat where that can't be told. The sidecar checks each member in Microsoft's directory, because the probe found outside accounts that a chat doesn't mark as guests.
- Search uses Microsoft's own search, which reaches old messages, if the probe shows that the token the sidecar already keeps opens it. Otherwise the sidecar searches recent messages itself. Either way the answer says how far it looked.
- The Graph token comes from the same page and the same kept sign-in as Outlook's. It is sealed apart, renewed at the call that needs it, and deleted when Teams is turned off or the person disconnects. A problem with Teams leaves mail, calendar, tasks and SharePoint working.
- Agents get only the text a reader would see, marked as untrusted. **Chats are not screened** by the mail screen, and the answers and the guide say so.

### Not in this change

- Any write: send, edit, delete, react, mark as read.
- Channels and teams.
- Screening chats with the model, those with people from outside included. The person decided that allowing such a chat is enough, with a warning beside the choice.
- Allowing all chats with people from outside at once, or by person or organization.
- The text of app messages, cards and forwarded messages, and pictures, reactions, recordings and transcripts. The answer says that one was there.
- Telling agents about new messages, or any reading in the background.
- Opening Teams itself in the sign-in browser, and keeping a refresh token.
- Personal and government Teams, and tenants that serve Outlook through Defender for Cloud Apps (`*.mcas.ms`).

## Capabilities

### New Capabilities
- `outlook/teams-connection`: connecting Teams with the kept Microsoft sign-in, the chats the person keeps private or allows, keeping its token apart, renewing it, and turning it off.
- `outlook/teams-reading`: which chats agents may read, the three read-only tools, what a message gives, search, and what is said about unchecked text.

### Modified Capabilities

None yet in `openspec/specs/`. Three requirements this change widens are still in open changes, so they can't be modified here. Once those are archived, and before this one is, add deltas for them:

| Capability | Requirement | Open change |
|---|---|---|
| `outlook/connection` | "The token goes only to Outlook": the Graph token goes to Graph, and Outlook's token may also go to Microsoft's search | `outlook-rest-streamed-signin` |
| `outlook/sign-in-browser` | "The browser reaches only Microsoft": Graph's host is added while Teams is connected | `outlook-rest-streamed-signin` |
| `outlook/permission-levels` | "Levels are set per service": Teams is a service too | `outlook-drafts-before-organize` |

`sharepoint-read-only` must be merged first: this change builds on its sessions and renewals per service.

## Impact

- **Code:** `outlook/src/lollo_outlook/`: new Teams modules, and changes to the sign-in, proxy hosts, policy, service, log scrubbing, page and tool registration. A licence notice for what is ported from [`msteams-mcp`](https://github.com/m0nkmaster/msteams-mcp) (MIT), if Microsoft's search is used.
- **Earlier decision:** `outlook-rest-streamed-signin` removed Graph from this service, because redeeming the web app's refresh token was fragile. Nothing is redeemed here: the sidecar only takes a token the page sends by itself.
- **Stack:** no new container, network, volume, secret, profile, tunnel route or MCP entry. `compose/outlook.yml` and `check_outlook` should not change.
- **Docs:** `docs/outlook.md` (what the kept sign-in is used for, the security model), `outlook/README.md` (where each credential goes, the browser's hosts, the exceptions to screening), `outlook/DESIGN.md`, AGENTS.md's Outlook line, ARCHITECTURE.md, `docs/architecture.md` and the Outlook diagrams.
- **Tenant rules:** no approval is needed, but the tenant can still refuse a sign-in from a server. The guide tells people to get their IT department's agreement before using a company account.
- **Other people:** colleagues don't know that an agent can read what they write. The page and the guide say so before the person turns it on.
