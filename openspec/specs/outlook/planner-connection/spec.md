# outlook/planner-connection Specification

## Purpose

Lets the person connect Microsoft Planner with the Microsoft sign-in the Outlook page already keeps, and decide how far agents may go, in which plans and with which colleagues, while a problem with Planner never costs them their mail.

## Requirements

### Requirement: Planner is off until the person connects it
Planner SHALL be a service on the Outlook page and SHALL be off until the person connects it. While it is off, the sidecar SHALL ask Microsoft for nothing of Planner and refuse every Planner tool. No tool SHALL connect it, or show or change its level or its lists.

#### Scenario: After the upgrade
- **WHEN** a stack with a connected mailbox is upgraded to the version with Planner
- **THEN** Planner is off, the mailbox stays connected, and the person's other levels are as they were

#### Scenario: Saving the other levels
- **WHEN** Planner is at `edit` and the person saves the mail level on the page
- **THEN** Planner's level and both its lists stay as they were

### Requirement: Planner has five levels, checked when a tool runs
Planner's levels SHALL be, lowest first, `readonly`, `create`, `edit`, `manage` and `full`, each allowing everything the ones below it allow. The sidecar SHALL check the level each time a tool runs, and a refusal SHALL name the level that is needed and say that the person can set it on the Outlook page.

#### Scenario: A tool above the level
- **WHEN** Planner is at `readonly` and an agent creates a task
- **THEN** nothing is created and the answer says that it needs Planner at `create`

#### Scenario: An unknown level in the stored policy
- **WHEN** the stored policy holds a Planner level the sidecar doesn't know
- **THEN** Planner loads as off

### Requirement: What each Planner level adds
Each level SHALL add, to the levels below it:
- `readonly`: reading plans, buckets, tasks and their details.
- `create`: creating a task, unassigned or assigned to the person.
- `edit`: changing the person's own tasks.
- `manage`: changing any task, assigning tasks to people on the assignee list, and taking people off a task.
- `full`: deleting any task, the person's own included.

#### Scenario: A higher level includes the lower ones
- **WHEN** Planner is at `manage` and an agent reads a plan, creates a task in a listed plan and changes a task of the person's own there
- **THEN** all three run

### Requirement: The person lists the plans agents may write in
The page SHALL let the person list up to 50 plans, chosen from their plans or added by a plan's link. Agents SHALL write only in listed plans, whatever the level. An empty list SHALL allow no write.

#### Scenario: Nothing listed yet
- **WHEN** Planner is at `full` and no plan is listed
- **THEN** agents can read plans, and every write is refused with an answer that names the list on the Outlook page

#### Scenario: A plan is taken off the list
- **WHEN** an agent created a task in a listed plan and the person then takes the plan off the list
- **THEN** the agent can still read the task and can no longer change it

### Requirement: The person lists who agents may assign tasks to
The page SHALL have an assignee list of its own, of addresses and `@domain` entries, apart from mail's allowed recipients. An empty list SHALL allow no one but the person, and the page SHALL say that this differs from mail's list, where empty means no restriction.

#### Scenario: Mail's list does not count
- **WHEN** `hal@example.com` is an allowed recipient for mail and is not on the assignee list
- **THEN** no agent can assign a task to `hal@example.com`

#### Scenario: An empty list
- **WHEN** Planner is at `manage` and the assignee list is empty
- **THEN** agents can assign tasks only to the person

### Requirement: The page says what agents read and who sees what they write
Before the person sets a level, the page SHALL say that agents read every plan the account can open, that nothing checks its text for instructions meant for agents, that what agents write shows to everyone in the plan under the person's name, and that a company account needs the IT department's agreement.

#### Scenario: Before the first level is set
- **WHEN** the person has connected Planner and opens its section
- **THEN** the page states each of those points next to the level choices

### Requirement: The page says what can't be undone
The page SHALL say that only `full` lets agents delete, that a deleted task can't be recovered, and that text an agent overwrites can't be brought back either. It SHALL say that a task is the person's own when they are its only assignee, also when a colleague created it.

#### Scenario: Choosing a level
- **WHEN** the person opens Planner's level choices
- **THEN** `full` alone is marked as deleting for good, and `edit` and `manage` say whose tasks agents can overwrite

### Requirement: Planner connects with the kept sign-in
When the person connects Planner with a mailbox connected, the sidecar SHALL first try the kept Microsoft sign-in, without the person. When Microsoft asks for the person, the page SHALL offer to sign in in the streamed browser. It SHALL register no app and ask for no permission beyond those Outlook's own page already has. When the token has no permission that opens Planner, Planner SHALL stay not connected and the page SHALL say so.

#### Scenario: Teams already keeps a token
- **WHEN** Teams is connected with a token that also opens Planner, and the person connects Planner
- **THEN** Planner connects without opening the sign-in browser

#### Scenario: The permission is missing
- **WHEN** Outlook's page gives a Graph token that can't open Planner
- **THEN** the page says that this account gives no access to Planner, and mail works

### Requirement: Teams and Planner share one Graph token
The sidecar SHALL keep one Microsoft Graph token for both, while either is connected, and SHALL delete it from memory and from the volume when neither is. Connecting or turning off one SHALL NOT let agents use the other, nor change the other's settings.

#### Scenario: Planner without Teams
- **WHEN** Planner is connected and Teams is off
- **THEN** agents can read plans, and every Teams tool is refused

#### Scenario: Teams is turned off
- **WHEN** both are connected and the person turns Teams off
- **THEN** Planner goes on without a new sign-in

#### Scenario: The last one is turned off
- **WHEN** Teams is off and the person turns Planner off
- **THEN** the volume holds no Graph token, and mail works

### Requirement: The Graph token is kept sealed and goes only to Graph
The token SHALL be kept only on the Outlook sidecar's own volume, encrypted with the stack's Outlook key, and SHALL NOT be written unencrypted, logged, shown on the page or returned from a tool. It SHALL be sent only to Microsoft Graph, directly and over HTTPS, following no redirect.

#### Scenario: Canaries in the logs
- **WHEN** Planner is used and renewed with a known token, and a write fails
- **THEN** no log line holds the token, a task's text, a plan's title or a person's name

### Requirement: Planner belongs to the connected account
Planner's level and lists SHALL hold only for the account they were set for. Connecting another mailbox SHALL turn Planner off, empty both lists and delete the token.

#### Scenario: Another mailbox is connected
- **WHEN** Planner is at `manage` for `alfred@example.com` and the person connects `hal@example.com`
- **THEN** agents can neither read nor write any plan until the person connects Planner again

### Requirement: Planner and the other services fail apart
A Graph token that can't be renewed SHALL NOT mark Outlook or SharePoint as expired. A mail tool SHALL NOT wait for a Graph token. When Planner can't be reached, its tools and the page SHALL say why.

#### Scenario: Microsoft's page sends no Graph token
- **WHEN** a renewal gets Outlook's token and no Graph token
- **THEN** mail works, and the Planner tools say why plans can't be reached

### Requirement: The sign-in browser reaches Graph for Planner
While Planner is connected or connecting, the sign-in browser's proxy SHALL allow Microsoft Graph's host, by its exact name, and no host of Planner itself. While neither Planner nor Teams is, it SHALL refuse it.

#### Scenario: Both are off
- **WHEN** Teams and Planner are off and a page in the sign-in browser calls `graph.microsoft.com`
- **THEN** the proxy refuses it

### Requirement: The guide says what Planner access is
The user guide SHALL say what each level allows, that the limits are the sidecar's and not Microsoft's, that the kept token could do far more than Planner, that deleted tasks can't be recovered, that this way in uses no app approval and needs the IT department's agreement for a company account, and that Microsoft can end it without notice.

#### Scenario: A person reads the security model
- **WHEN** a person reads the Outlook guide's security model
- **THEN** it states each of those points in plain words
