# Spec Delta

## MODIFIED Requirements

### Requirement: Levels are set per service on the Outlook page and checked when a tool runs
The person SHALL set mail, calendar, tasks, SharePoint, Teams and Planner each to off or one of that service's levels, on the Outlook page only. The sidecar SHALL check the level each time a tool runs, and SHALL refuse a tool the level does not allow, with an answer that names the level the tool needs and says the person can raise it on the Outlook page. No tool SHALL show or change a level.

#### Scenario: A tool above the level
- **WHEN** mail is at `readonly` and an agent calls a tool that writes a draft
- **THEN** the tool does nothing and the answer says it needs mail at `drafts`, which the person can set on the Outlook page

#### Scenario: A service that is off
- **WHEN** mail is off and an agent calls a mail tool that only reads
- **THEN** the tool is refused

#### Scenario: SharePoint is off
- **WHEN** SharePoint is off and an agent calls a SharePoint tool
- **THEN** the tool is refused and nothing is sent to SharePoint

#### Scenario: Planner is off
- **WHEN** Planner is off, Teams is on, and an agent calls a Planner tool
- **THEN** the tool is refused and Microsoft is asked for nothing of Planner
