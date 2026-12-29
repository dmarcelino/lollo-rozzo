# Proposal

## Why

Much of a person's work is tracked in Microsoft Planner. Agents can already read their mail and calendar, and with `sharepoint-read-only` and `teams-read-only` their files and chats, but not their plans. Planner is also a place where an agent is useful for more than reading: noting a task found in a mail thread, or keeping the person's own tasks up to date.

The supported way, an app registered with Microsoft, stays the better choice where an admin grants one. This change is for accounts where that isn't available. It registers no app and asks the tenant for no new permission: the Microsoft Graph token that `teams-read-only` takes from Outlook's own page also opens Graph's documented Planner API. A test on one real tenant read plans, created a task and deleted it (design.md).

## What Changes

- The person can connect **Planner** on the `/outlook/` page and set how far agents may go. It is off by default.
- There are five levels, lowest first, each including the ones before it:

| Level | Adds | Where |
|---|---|---|
| `readonly` | Reading plans, buckets, tasks and their details | Every plan the account can open |
| `create` | Creating a task, unassigned or assigned to the person | Listed plans |
| `edit` | Changing the person's own tasks | Listed plans |
| `manage` | Changing anyone's task, assigning it to people on the assignee list, and taking people off it | Listed plans |
| `full` | Deleting tasks, the person's own included | Listed plans |

- **A task is the person's own when they are its only assignee.** Who created it doesn't matter.
- The person keeps **two lists** on the page: the plans agents may write in, and the people agents may assign tasks to. The second is separate from mail's allowed recipients. Both start empty, and empty allows nothing.
- **Only `full` can delete,** and deleting is permanent: Microsoft offers no way to recover a deleted task. The page says so before the person picks that level.
- Every write is checked against the task as it is at that moment, and one whose outcome is unknown is never repeated.
- The Graph token is shared with Teams: kept while either is connected, deleted when neither is. A problem with Planner leaves mail, calendar, tasks, SharePoint and Teams' settings as they were.
- Agents get only the text a reader would see, marked as untrusted. **Planner text is not screened** by the mail screen, and the answers and the guide say so.

### Not in this change

- Creating, changing or deleting plans, buckets and groups, and moving a task to another plan.
- Premium plans, which Graph's Planner API doesn't reach, and Project for the web.
- Microsoft To Do, which is the existing `tasks` service.
- Adding or changing a task's links and attachments, labels and comments. Links are read only.
- Telling agents about changes to a plan, or any work in the background.
- Screening Planner text with the model.
- A history of what agents changed, with the earlier text, to put things back from. A good next step, since a change can't be undone either (design.md, D3).

## Capabilities

### New Capabilities
- `outlook/planner-connection`: connecting Planner with the kept sign-in, the five levels, the two lists, what the page says before a level is chosen, sharing the Graph token with Teams, and turning it off.
- `outlook/planner-reading`: the reading tools, which plans they cover, what a task gives, and what is said about unchecked text.
- `outlook/planner-writing`: creating, changing, assigning and deleting tasks, whose tasks each level covers, and how a write is checked and reported.

### Modified Capabilities

None yet. These requirements have to change, but most aren't in `openspec/specs/` yet, and the first is due to be changed by open changes before this one. Add the deltas once those changes are archived, and before this one is:

| Capability | Requirement | What changes | Wait for |
|---|---|---|---|
| `outlook/permission-levels` | "Levels are set per service on the Outlook page and checked when a tool runs" | Planner is a service too | `teams-read-only`, which adds Teams to it |
| `outlook/teams-connection` | "Teams is off until the person connects it" | While Teams is off, the shared token may be kept for Planner | `teams-read-only` |
| `outlook/teams-connection` | "A sign-in without chat access says so" | A token without chat access may be kept for Planner | `teams-read-only` |
| `outlook/teams-connection` | "Turning off and disconnecting delete the token" | Turning Teams off deletes the token only when Planner is off too | `teams-read-only` |
| `outlook/teams-connection` | "The sign-in browser reaches Graph only for Teams" | Or for Planner | `teams-read-only` |
| `outlook/sign-in-browser` | "The browser reaches only Microsoft" | Graph's host while Teams or Planner is connected | `outlook-rest-streamed-signin` |

`teams-read-only` must be merged first: this change builds on its token, renewals and proxy host.

## Impact

- **Code:** `outlook/src/lollo_outlook/`: new Planner modules, and changes to the policy, the Graph session, the sign-in, the proxy's hosts, the service, the page and the tool registration. A licence notice if code is ported from [`owa-planner`](https://github.com/damsleth/owa-tools) (MIT).
- **Rules:** this is the first use of the Graph token that writes. Teams' and SharePoint's `GET`-only rules stay as they are, and Planner's writes go through a class of their own.
- **Stack:** no new container, network, volume, secret, profile, tunnel route or MCP entry. `compose/outlook.yml` and `check_outlook` should not change.
- **Docs:** `docs/outlook.md`, `outlook/README.md` (rules, where the token goes, the browser's hosts, the exceptions to screening), `outlook/DESIGN.md`, AGENTS.md's Outlook line, ARCHITECTURE.md, `docs/architecture.md` and the Outlook diagrams.
- **Tenant rules:** no approval is needed, but the tenant can still refuse a sign-in from a server. The guide tells people to get their IT department's agreement before using a company account.
- **Other people:** what an agent writes shows in a plan colleagues use, under the person's name. The page and the guide say so.
