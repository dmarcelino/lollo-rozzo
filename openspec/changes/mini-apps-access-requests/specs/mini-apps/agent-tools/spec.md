## MODIFIED Requirements

### Requirement: Tools for code, never for data or control
The service SHALL offer agents MCP tools to create an app, save a version (its HTML, the libraries it uses and optional migration steps), read the code and metadata of a version, list apps and list an app's versions. It SHALL offer no tool that reads data, grants or access requests, or that publishes, restores, shares, approves, declines or deletes.

#### Scenario: Tool list
- **WHEN** an agent lists the Mini Apps tools
- **THEN** it sees only the create, save, read-code and two list tools

#### Scenario: Agent asks to publish
- **WHEN** an agent tries to publish a draft of a shared app
- **THEN** no tool does it, and the save result tells the agent the owner publishes it on the app's page

#### Scenario: Agent asks who wants access
- **WHEN** an agent asks which people requested access to an app
- **THEN** no tool returns it, and the agent can only point the person to the requests page

### Requirement: Results give the person a link
`app_create` and every save SHALL return the app's URL on the apps host, its page's URL under `/mini-apps/` on the lollo host, and whether the saved version is live for everyone or a draft awaiting publication, so the agent can tell the person.

#### Scenario: Save to a shared app
- **WHEN** an agent saves a version of an app with grants
- **THEN** the result holds the app's URL and its page's URL, and says the version is a draft the owner must publish on that page
