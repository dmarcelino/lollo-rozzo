# Spec Delta

## MODIFIED Requirements

### Requirement: Request bodies have a size cap
Every lollo service (landing, the vault, Gmail triggers, News Radar, the code editor's gate, the browser, notifications and the mail screen) SHALL refuse with 413 an HTTP request whose body exceeds its route's cap, before the handler reads it. The default cap is 1 MiB, and MCP endpoints and internal APIs are included.

#### Scenario: Oversized declared body to the vault's redeem
- **WHEN** a caller posts to the vault's `/redeem` with `Content-Length` of 2 MiB
- **THEN** the vault answers 413 without reading the body, and keeps running unlocked

#### Scenario: Oversized body without a declared length
- **WHEN** a caller streams a chunked body of more than 1 MiB to a lollo service's `/mcp`
- **THEN** the service answers 413 once the cap is passed and stops reading

#### Scenario: A normal request
- **WHEN** an agent's MCP call or a person's form post is under the cap
- **THEN** it is handled as before

#### Scenario: Oversized request to the mail screen
- **WHEN** Gmail triggers, or any container on the stack network, posts more than the mail screen's cap to `/screen/v1/check`
- **THEN** the mail screen answers 413 without reading the body and calls no model
