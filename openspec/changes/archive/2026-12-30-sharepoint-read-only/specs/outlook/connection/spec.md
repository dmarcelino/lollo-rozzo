# Spec Delta

## MODIFIED Requirements

### Requirement: The token goes only to Outlook
The sidecar SHALL send Outlook's token and Outlook's cookies only to Outlook's API host over HTTPS, directly, never through a proxy. It SHALL follow a next-page link only on that host, and refuse one elsewhere. One exception: for a search of Teams chats, while Teams is connected, it SHALL send the token, without the cookies, to Microsoft's search at one fixed address.

#### Scenario: A next-page link to another host
- **WHEN** a list answer's next-page link names another host
- **THEN** the sidecar refuses it, sends no request there, and the tool returns what it had with an error

#### Scenario: A search of Teams chats
- **WHEN** Teams is connected and an agent searches chats
- **THEN** Outlook's token goes to Microsoft's search at its one address, without the cookies, and the messages found are fetched from Microsoft Graph with Graph's own token, never Outlook's

#### Scenario: Teams is off
- **WHEN** Teams is off and agents use the mail, calendar and task tools
- **THEN** Outlook's token goes to Outlook's API host alone

#### Scenario: A SharePoint page
- **WHEN** SharePoint is on and an agent reads a SharePoint page
- **THEN** the request to SharePoint carries SharePoint's own cookies, and neither Outlook's token nor Outlook's cookies
