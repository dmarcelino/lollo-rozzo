# Proposal

## Why

Agents can read the person's mail and calendar, but not the SharePoint documents that mail links to, nor look for a document on a site the person uses. Microsoft Graph with an app registration is the supported way to do that, and stays the better choice where an admin grants one. This change is for accounts where that isn't available, the same case the Outlook sidecar covers today.

The person decided to build it before a probe on a real tenant. What was not measured is written down as assumptions in design.md, and a check on a real tenant must pass before this is released.

## What Changes

- The person can turn on **SharePoint: read-only** on the `/outlook/` page, enter their SharePoint address, and list the sites and OneDrives agents may read. It is off by default, and an empty list means no sites.
- The sign-in the Outlook sidecar already keeps also opens SharePoint. SharePoint's cookies are kept sealed and apart from Outlook's session, and renewed without the person where Microsoft allows it. SharePoint expiring, failing or being refused leaves mail, calendar and tasks working.
- Agents get six read-only tools: `sharepoint_sites`, `sharepoint_search`, `sharepoint_libraries`, `sharepoint_list_folder`, `sharepoint_read_page` and `sharepoint_download_file`.
- The page and file tools take a path or a link from a mail: a document's address, a viewer link (`Doc.aspx?sourcedoc=…`) or a direct link (`/:x:/r/…`).
- When an agent asks for a site that isn't listed, the tool names the site and the page offers it to the person to add.
- A page's text goes through the same text cleaning and screening as mail, in numbered parts so that a long page is not cut in the middle. A file is delivered as it is, marked `unscreened` when screening is on.
- A new agent skill, `using-sharepoint`, with a helper that saves a file to the agent's workspace without printing its content.

### Not in this change

- Any write to SharePoint: upload, edit, delete, share, create a folder.
- Sharing links (`/:x:/s/…`, `/:x:/g/…`): refused with a clear message. Opening one may change who has access, and that has not been checked.
- Extracting text from Office and PDF files in the sidecar.
- The tenant's root site, lists other than document libraries, and Teams chats.
- A Graph fallback, more than one tenant, SharePoint outside `sharepoint.com`, and tenants that serve SharePoint through Defender for Cloud Apps (`*.mcas.ms`).

## Capabilities

### New Capabilities
- `outlook/sharepoint-connection`: turning SharePoint on, its address, connecting and renewing it with the kept Microsoft sign-in, keeping it apart from Outlook, and what the sign-in browser may reach for it.
- `outlook/sharepoint-reading`: the sites agents may read, the read-only tools, links, search, pages, files, and what is screened.

### Modified Capabilities

None yet in `openspec/specs/`. Three requirements this change widens are still in open changes, so they can't be modified here. Once those changes are archived, and before this one is, add deltas for them:

| Capability | Requirement | Open change |
|---|---|---|
| `outlook/connection` | "The token goes only to Outlook": SharePoint's cookies go to SharePoint | `outlook-rest-streamed-signin` |
| `outlook/sign-in-browser` | "The browser reaches only Microsoft": the person's two SharePoint hosts are added | `outlook-rest-streamed-signin` |
| `outlook/permission-levels` | "Levels are set per service": SharePoint is a service too | `outlook-drafts-before-organize` |

`screen-outlook-mail` should be archived first too: page screening builds on its `outlook/mail-screening` and `outlook/readable-text`.

## Impact

- **Code:** `outlook/src/lollo_outlook/` (new SharePoint modules; changes to the sign-in, session, proxy hosts, policy, gate, paging, log scrubbing, page and tools) and a licence notice for what is ported from [`sharepoint-access`](https://github.com/weirdapps/sharepoint-access) (MIT).
- **Agent skills:** a new `agent-skills/using-sharepoint/`.
- **Stack:** no new container, network, volume, secret, profile, tunnel route or MCP entry. `compose/outlook.yml` and `check_outlook` should not change.
- **Docs:** `docs/outlook.md` says the kept cookies are used only to renew Outlook, which stops being true. Also `outlook/README.md`, `outlook/DESIGN.md`, `agent-skills/README.md`, AGENTS.md's Outlook line, ARCHITECTURE.md, `docs/architecture.md` and the Outlook diagrams.
- **Tenant rules:** this reaches SharePoint without the tenant's app consent. The guide tells people to get their IT department's agreement before using a company account.
