# Spec Delta

## MODIFIED Requirements

### Requirement: The mail screen runs with its callers
A stack SHALL run the mail screening service, `lollo-mail-screen`, whenever `lollo-gmail-triggers` or `lollo-outlook` is on, and not otherwise. It has no profile of its own, no page and no tunnel route. It SHALL run read-only, as a non-root user, with every capability dropped, no volume and no host path, on the stack's default network only.

#### Scenario: Gmail triggers on
- **WHEN** a stack has `lollo-gmail-triggers` on
- **THEN** `lollo-mail-screen` runs, and the lollo host routes nothing to it

#### Scenario: Outlook on alone
- **WHEN** a stack has `lollo-outlook` on and `lollo-gmail-triggers` off
- **THEN** `lollo-mail-screen` runs, and the lollo host routes nothing to it

#### Scenario: Gmail triggers off
- **WHEN** a stack has neither `lollo-gmail-triggers` nor `lollo-outlook` on
- **THEN** `lollo-mail-screen` does not run

#### Scenario: Hardening is checked
- **WHEN** a stack's rendered configuration gives `lollo-mail-screen` a writable root, a capability, a volume, a bind mount or a network other than the default one
- **THEN** `lolloctl check` refuses the stack and names the service

### Requirement: Each caller has its own token
The service SHALL accept a screening request only at `/screen/v1/check`, with the token of a listed caller. Each caller's token SHALL be 64 lowercase hex characters, made once per stack and never rotated by lolloctl, and held only by that caller and the service. The callers are Gmail triggers (`SCREEN_TOKEN_GMAIL_TRIGGERS`) and Outlook (`SCREEN_TOKEN_OUTLOOK`).

#### Scenario: A request without a token
- **WHEN** any container on the stack network posts to `/screen/v1/check` with no token or a wrong one
- **THEN** the service answers 401, calls no model and screens nothing

#### Scenario: Who holds the token
- **WHEN** the stack's rendered Compose configuration is inspected
- **THEN** only `lollo-gmail-triggers` and `lollo-mail-screen` have `SCREEN_TOKEN_GMAIL_TRIGGERS` in their environment, only `lollo-outlook` and `lollo-mail-screen` have `SCREEN_TOKEN_OUTLOOK`, and `lolloctl check` refuses the stack otherwise

#### Scenario: A browser-shaped request
- **WHEN** a request to `/screen/v1/check` carries an `Origin` header or a Cloudflare tunnel header
- **THEN** the service refuses it

#### Scenario: One caller at its daily cap
- **WHEN** Outlook has used its daily number of model calls
- **THEN** Gmail triggers' requests still reach the model
