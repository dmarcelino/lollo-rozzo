# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: The sign-in browser reaches Graph only for Teams`
- TO: `### Requirement: The sign-in browser reaches Graph only for Teams or Planner`

## MODIFIED Requirements

### Requirement: Teams is off until the person connects it
Teams SHALL be a service on the Outlook page and SHALL be off until the person connects it. While it is off, the sidecar SHALL ask Microsoft for no chat, keep no Microsoft Graph token for Teams and refuse every Teams tool. The one token both share MAY then be kept for Planner alone, while Planner is connected. No tool SHALL connect it or change its settings.

#### Scenario: After the upgrade
- **WHEN** a stack with a connected mailbox is upgraded to the version with Teams
- **THEN** Teams is off, the mailbox stays connected, and the person's other levels are as they were

#### Scenario: Saving the other levels
- **WHEN** agents may read chats and the person saves the mail level on the page
- **THEN** Teams stays as it was, with the same private and allowed chats

#### Scenario: Off while Planner is connected
- **WHEN** Teams is off, Planner is connected, and an agent calls a Teams tool
- **THEN** the tool is refused, though a Graph token is kept for Planner

### Requirement: A sign-in without chat access says so
When Microsoft gives no token that can read chats, Teams SHALL stay not connected and the page SHALL say so. The sidecar SHALL NOT ask Microsoft for that permission, nor keep the token it got, unless Planner is connected and the token opens Planner.

#### Scenario: The permission is missing
- **WHEN** Planner is off and the token Outlook's page uses for Graph does not hold a permission to read chats
- **THEN** nothing is stored, the page says that this account gives no access to chats, and mail works

#### Scenario: The token opens Planner only
- **WHEN** Planner is connected, the person connects Teams, and the token can't read chats
- **THEN** Teams stays not connected and the page says so, and Planner goes on with that token

### Requirement: Turning off and disconnecting delete the token
Turning Teams off SHALL end a Teams renewal under way and every cursor, leaving the other services connected. It SHALL delete the Graph token from memory and from the volume, unless Planner is connected and can use it. The lists of private and of allowed chats SHALL stay for the next time. Disconnecting on the page SHALL always delete the token.

#### Scenario: Teams is turned off
- **WHEN** Planner is off and the person turns Teams off
- **THEN** the volume holds no Graph token, the Teams tools are refused, and mail works

#### Scenario: Turned on again
- **WHEN** the person connects Teams again with the same account
- **THEN** agents can read again, and the chats marked private or allowed earlier still are

#### Scenario: Teams is turned off while Planner is connected
- **WHEN** Planner is connected with the same token and the person turns Teams off
- **THEN** the Teams tools are refused, and Planner goes on without a new sign-in

### Requirement: The sign-in browser reaches Graph only for Teams or Planner
While Teams or Planner is connected or connecting, the sign-in browser's proxy SHALL also allow Microsoft Graph's host, by its exact name. It SHALL NOT allow it while both are off, and SHALL allow no host of Teams or Planner itself for this.

#### Scenario: Both are off
- **WHEN** Teams and Planner are off and a page in the sign-in browser calls `graph.microsoft.com`
- **THEN** the proxy refuses it
