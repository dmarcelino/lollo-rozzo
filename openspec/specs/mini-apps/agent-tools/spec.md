# mini-apps/agent-tools Specification

## Purpose

Defines what agents can do with Mini Apps through MCP and the skill (create apps, save versions, read code, list apps and versions) and what stays the person's alone.

## Requirements

### Requirement: Tools for code, never for data or control
The service SHALL offer agents MCP tools to create an app, save a version (its HTML, the libraries it uses and optional migration steps), read the code and metadata of a version, list apps and list an app's versions. It SHALL offer no tool that reads data or grants, publishes, restores, shares or deletes.

#### Scenario: Tool list
- **WHEN** an agent lists the Mini Apps tools
- **THEN** it sees only the create, save, read-code and two list tools

#### Scenario: Agent asks to publish
- **WHEN** an agent tries to publish a draft of a shared app
- **THEN** no tool does it, and the save result tells the agent the owner publishes it on the app's page

### Requirement: Registered in the shared MCP list
With the profile on, `lolloctl mcp` SHALL register the service at `http://lollo-mini-apps:8000/mcp` in the shared MCP list, and SHALL remove the entry when the profile is turned off. The service SHALL be on the `agents` network and in `NO_PROXY`.

#### Scenario: Profile turned off
- **WHEN** an operator removes `lollo-mini-apps` from a stack's list
- **THEN** the Mini Apps entry is gone from that stack's MCP list

### Requirement: Results give the person a link
`app_create` and every save SHALL return the app's URL on the apps host and whether the saved version is live for everyone or a draft awaiting publication, so the agent can tell the person.

#### Scenario: Save to a shared app
- **WHEN** an agent saves a version of an app with grants
- **THEN** the result holds the app's URL and says the version is a draft the owner must publish

### Requirement: Saves are checked
A save SHALL be refused, with nothing stored, when its file passes the version size limit, its migration steps are invalid, or the stack has reached its app limit. The error SHALL name the limit or the step.

#### Scenario: Too large
- **WHEN** an agent saves an HTML file over 384 KiB
- **THEN** the save fails with an error naming the size limit, and no version is added

### Requirement: An agent's name is its own claim
When a tool call names the agent, the service SHALL record it with the version, and pages SHALL show it as the agent's claim ("an agent that calls itself ..."), cleaned of invisible characters.

#### Scenario: Version history
- **WHEN** the owner opens an app's versions
- **THEN** each version shows when it was saved and the name the agent gave, marked as its claim

### Requirement: The skill teaches the format and the limits
A skill installed by `lolloctl skills` SHALL teach the one-file format, the SDK, the two scopes, the migration steps, reading both data shapes when no step fits, and that the person publishes, shares, restores and deletes on the page. Its text SHALL stay generic.

#### Scenario: Agent builds an app
- **WHEN** a person asks their agent for a shopping list app
- **THEN** the agent follows the skill: one HTML file, data through the SDK in `shared`, and the URL given to the person
