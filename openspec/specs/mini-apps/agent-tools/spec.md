# mini-apps/agent-tools Specification

## Purpose

Defines what agents can do with Mini Apps through MCP and the skill (create apps, save versions, read code, list apps and versions) and what stays the person's alone.

## Requirements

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

### Requirement: Registered in the shared MCP list
With the profile on, `lolloctl mcp` SHALL register the service at `http://lollo-mini-apps:8000/mcp` in the shared MCP list, and SHALL remove the entry when the profile is turned off. The service SHALL be on the `agents` network and in `NO_PROXY`.

#### Scenario: Profile turned off
- **WHEN** an operator removes `lollo-mini-apps` from a stack's list
- **THEN** the Mini Apps entry is gone from that stack's MCP list

### Requirement: Results give the person a link
`app_create` and every save SHALL return the app's URL on the apps host, its page's URL under `/mini-apps/` on the lollo host, and whether the saved version is live for everyone or a draft awaiting publication, so the agent can tell the person.

#### Scenario: Save to a shared app
- **WHEN** an agent saves a version of an app with grants
- **THEN** the result holds the app's URL and its page's URL, and says the version is a draft the owner must publish on that page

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
A skill installed by `lolloctl skills` SHALL teach the one-file format, the SDK, the two scopes, the migration steps, reading both data shapes when no step fits, that the person publishes, shares, restores and deletes on the page, and what fails in the sandbox and how to catch it before a save. It SHALL ship a worked example app and a checker for an app's scripts in its folder. Its text SHALL stay generic.

#### Scenario: Agent builds an app
- **WHEN** a person asks their agent for a shopping list app
- **THEN** the agent follows the skill: one HTML file, data through the SDK in `shared`, and the URL given to the person

#### Scenario: Agent reads the skill before an app
- **WHEN** an agent loads the skill
- **THEN** it learns to tell people apart by `whoami().email`, never by a name they type; that `alert`, `confirm` and `prompt` do nothing (`confirm` returns `false`); that there is no live sync; that editors can change or delete everyone's `shared` data, which it tells the person before they share with editors; to check the app's scripts before every save with the skill's checker, which parses each as the browser will; and to fix the save's warnings

#### Scenario: Agent builds a poll for friends
- **WHEN** a person asks their agent for an app where each friend marks their own answers
- **THEN** the skill points the agent to the worked example, which finds each person's record by the email `whoami` gives, and tells the agent to explain that friends need edit access to answer, and that edit access lets them change everyone's answers

#### Scenario: Example installed
- **WHEN** an operator runs `lolloctl skills alfred`
- **THEN** the stack's `mini-apps` skill folder holds `SKILL.md`, `check-app.mjs` and `examples/rsvp.html`

### Requirement: Saves report code that cannot work in the sandbox
`app_create` and `app_save_version` SHALL return `warnings`, a list of short sentences, one for each kind of problem found in the HTML. Each says what was found and what to do instead. An empty list SHALL mean none was found. A warning SHALL NOT refuse the save.

#### Scenario: Version uses confirm
- **WHEN** an agent saves HTML that calls `confirm(` and `alert(`
- **THEN** the version is saved, and `warnings` holds a sentence saying the sandbox ignores `alert`, `confirm` and `prompt`, `confirm` returns `false`, and messages belong in the page

#### Scenario: Clean file
- **WHEN** an agent saves the skill's worked example unchanged
- **THEN** `warnings` is an empty list

### Requirement: The warnings checked
Warnings SHALL cover:
- `alert`, `confirm` or `prompt` called;
- `fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource` or `sendBeacon` used;
- an outside address in a `src` or `href`, a CSS `url()` or an `@import`;
- an `<iframe>`;
- `localStorage`, `sessionStorage` or `document.cookie` used;
- no `<title>`;
- `htmPreact` without the `preact` library, or `Chart` without `chart`;
- a `lollo.store(...)` scope other than `shared` or `mine`.

#### Scenario: Preact without its library
- **WHEN** an agent saves HTML that uses `htmPreact` with `libraries` empty
- **THEN** `warnings` says to add `"preact"` to `libraries`

#### Scenario: Unknown scope
- **WHEN** an agent saves HTML that calls `lollo.store("everyone")`
- **THEN** `warnings` names the scope and says the scopes are `shared` and `mine`

#### Scenario: Script from a CDN
- **WHEN** an agent saves HTML with `<script src="https://cdn.example.com/lib.js">`
- **THEN** `warnings` says outside files never load and code must be inline or one of the libraries

#### Scenario: No title
- **WHEN** an agent saves HTML without a `<title>` element
- **THEN** `warnings` says to add one

### Requirement: Warnings read code, not text
The checks on code SHALL read only the page's JavaScript (its JavaScript `<script>` elements and `on*` attributes), never its text, and SHALL NOT count the app's own function or method of the same name as a call.

#### Scenario: Prose and the app's own dialog
- **WHEN** an agent saves HTML whose text says "tap to confirm (you can change it later)" and whose script defines a method `confirm(q) { ... }` in an object and calls it
- **THEN** `warnings` is an empty list

### Requirement: Warnings are told, never kept
Warnings SHALL appear only in the tool's result. The service SHALL NOT store them with the version, show them on any page or write them, or the code they quote, to its logs.

#### Scenario: Owner opens the versions
- **WHEN** the owner opens the versions of an app saved with warnings
- **THEN** the page shows no warnings

### Requirement: The skill teaches how to show an email address
The skill SHALL tell agents to write an email address in an app normally, as text the person can select, with no opt-out comment, entity or spelled-out form. It SHALL say that a `mailto:` link opens no email and closes the app.

#### Scenario: App with a contact
- **WHEN** a person asks their agent for an app that shows whom to write to
- **THEN** the skill has the agent put the address in the page as plain text, not as a `mailto:` link, and add nothing to protect it from rewriting

### Requirement: Saves warn about mailto links
The save warnings SHALL cover a `mailto:` address in an `href`, in the page's markup or set by its script. The sentence SHALL say that the link opens no email and closes the app, and to show the address as text. Text that only mentions `mailto:` or an email address SHALL give no warning.

#### Scenario: Link in the markup
- **WHEN** an agent saves HTML with `<a href="mailto:hal@example.com">`
- **THEN** the version is saved, and `warnings` holds the sentence about `mailto:` links

#### Scenario: Link built by a script
- **WHEN** an agent saves HTML whose script holds an htm template with `href=${"mailto:" + person.email}`
- **THEN** `warnings` holds the same sentence, once

#### Scenario: Address as text
- **WHEN** an agent saves HTML with `<p>Write to hal@example.com (no mailto: link here)</p>`
- **THEN** `warnings` is an empty list
