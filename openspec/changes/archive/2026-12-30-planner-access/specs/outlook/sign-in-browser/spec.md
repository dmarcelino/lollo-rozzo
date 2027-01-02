# Spec Delta

## MODIFIED Requirements

### Requirement: The browser reaches only Microsoft
The sign-in browser SHALL be on one internal network, shared only with `lollo-outlook`. Every request SHALL go through `lollo-outlook`'s proxy, which SHALL allow only HTTPS to Microsoft's sign-in and Outlook hosts, hosts the person allowed and, by exact name, Microsoft Graph's host while Teams or Planner is connected or connecting and the person's two SharePoint hosts while SharePoint is on. It SHALL refuse private, loopback, link-local and metadata addresses after resolving the name itself.

#### Scenario: A tracking image in a mail
- **WHEN** a page in the sign-in browser loads an image from a host that is neither Microsoft's nor allowed
- **THEN** the proxy refuses it

#### Scenario: Microsoft Graph while Teams or Planner is connected
- **WHEN** Teams or Planner is connected and a page in the sign-in browser calls `graph.microsoft.com`, then a name under it
- **THEN** the proxy lets the first through and refuses the second

#### Scenario: A name that resolves to a private address
- **WHEN** an allowed name resolves to a private or loopback address
- **THEN** the proxy refuses the connection

#### Scenario: SharePoint while it is on
- **WHEN** SharePoint is on for `example.sharepoint.com` and a page in the sign-in browser opens that host, then `other.sharepoint.com`
- **THEN** the proxy lets the first through and refuses the second
