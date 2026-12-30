# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: The Teams tools only read`
- TO: `### Requirement: The Teams reading tools only read`

## MODIFIED Requirements

### Requirement: The Teams reading tools only read
To list, read and search chats, the sidecar SHALL ask Microsoft Graph only with `GET`, and only for chats, their members and messages, and those members' sign-in names. The one other request SHALL be Microsoft's search, if it is used: a `POST` of a search to one fixed address. No reading tool SHALL send, change, delete, react or mark anything as read or unread, whatever Teams' level.

#### Scenario: Every tool against a recording Microsoft
- **WHEN** each Teams reading tool runs with valid arguments, at `readonly` and at `self-messages`
- **THEN** Graph has received only `GET` requests for those things, and any `POST` went to the search address alone

#### Scenario: An id that is a path
- **WHEN** an agent gives `19:x@thread.v2/../../me/messages` as a chat's id
- **THEN** the tool refuses it and sends no request
