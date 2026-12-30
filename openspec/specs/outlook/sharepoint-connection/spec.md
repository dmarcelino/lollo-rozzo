# outlook/sharepoint-connection Specification

## Purpose

Lets the person connect their SharePoint to the stack with the Microsoft sign-in the Outlook page already keeps, for reading only, so that agents can use it without the person while a problem with SharePoint never costs them their mail.

## Requirements

### Requirement: SharePoint is off until the person turns it on
SharePoint SHALL be a service on the Outlook page with two choices, off and `readonly`, and SHALL be off until the person turns it on. While it is off, the sidecar SHALL send nothing to SharePoint, keep no SharePoint cookie and refuse every SharePoint tool. No tool SHALL turn it on or change its settings.

#### Scenario: After the upgrade
- **WHEN** a stack with a connected mailbox is upgraded to the version with SharePoint
- **THEN** SharePoint is off, the mailbox stays connected, and the person's other levels are as they were

#### Scenario: Saving the other levels
- **WHEN** SharePoint is on and the person saves the mail level on the page
- **THEN** SharePoint stays on, with its address and sites unchanged

### Requirement: The person enters one SharePoint address
The page SHALL take exactly one tenant's address of the form `<tenant>.sharepoint.com`, and the sidecar SHALL derive the tenant's OneDrive host, `<tenant>-my.sharepoint.com`, from it. From a link to that tenant's SharePoint or OneDrive host, the page SHALL keep the address alone and add the site the link names to the site list. Anything else SHALL be refused with a message that shows the expected form. Changing the address SHALL delete the SharePoint session and the site list of the earlier one.

#### Scenario: An address with a path
- **WHEN** the person enters `https://example.sharepoint.com/sites/finance`
- **THEN** the address becomes `example.sharepoint.com` and `/sites/finance` is added to the site list, at once where the page's script runs and on saving otherwise

#### Scenario: A look-alike address
- **WHEN** the person enters `example.sharepoint.com.example.net`, `example-admin.sharepoint.com` or `sharepoint.com`
- **THEN** the page refuses it

### Requirement: A sign-in connects Outlook first, then SharePoint
With SharePoint on, a sign-in SHALL store the Outlook connection as soon as it has it, and only then open SharePoint in the same browser. A SharePoint step that fails, times out or is cancelled SHALL leave the Outlook connection in place, and the page SHALL show a status for each.

#### Scenario: SharePoint is refused
- **WHEN** the person signs in, Outlook connects, and Microsoft refuses SharePoint
- **THEN** the page shows Outlook as connected and SharePoint as not connected, with the reason

#### Scenario: Cancel during the SharePoint step
- **WHEN** the person presses "Cancel" after Outlook connected and while SharePoint is opening
- **THEN** Outlook stays connected and no SharePoint cookie is stored

### Requirement: Turning SharePoint on uses the kept sign-in first
When the person turns SharePoint on with a mailbox connected, the sidecar SHALL try to connect it with the kept Microsoft sign-in, without the person. When Microsoft asks for the person, the page SHALL offer to sign in to SharePoint in the streamed browser.

#### Scenario: The kept sign-in is enough
- **WHEN** the person turns SharePoint on and Microsoft accepts the kept sign-in
- **THEN** SharePoint connects without a sign-in form

#### Scenario: Microsoft asks for the person
- **WHEN** the person turns SharePoint on and Microsoft shows a sign-in form
- **THEN** the attempt stops, the page offers "Sign in to SharePoint", and the mailbox stays connected

### Requirement: SharePoint belongs to the connected account
The sidecar SHALL ask SharePoint whose session it got before it stores it, and SHALL store it only when that is the account of the connected mailbox. Connecting another mailbox SHALL delete the earlier account's SharePoint session.

#### Scenario: Another account answers
- **WHEN** SharePoint answers as `hal@example.com` while the connected mailbox is `alfred@example.com`
- **THEN** nothing is stored and the page says SharePoint came back as another account

### Requirement: Each SharePoint host connects on its own
The sidecar SHALL connect the tenant's SharePoint host and its OneDrive host each with the cookies that host set, and SHALL keep the status of each. One host failing SHALL NOT disconnect the other.

#### Scenario: An account without OneDrive
- **WHEN** the SharePoint host connects and the OneDrive host does not
- **THEN** tools for sites work, tools for a OneDrive answer that OneDrive is not connected, and the page shows both

### Requirement: The SharePoint session is kept sealed
SharePoint's cookies SHALL be kept only on the Outlook sidecar's own volume, encrypted with the stack's Outlook key, and SHALL NOT be written unencrypted, logged, shown on the page or returned from a tool. `lolloctl backup` SHALL NOT copy them.

#### Scenario: Canaries of both sessions in the logs
- **WHEN** Outlook and SharePoint are both connected with known secret values and each is renewed
- **THEN** no log line holds a value of either session

### Requirement: SharePoint's cookies go only to the host that set them
The sidecar SHALL send a SharePoint cookie only over HTTPS, directly, to one of the person's two SharePoint hosts, and only where the cookie's own domain covers that host. It SHALL never send Outlook's token or Microsoft's sign-in cookies to SharePoint, nor SharePoint's cookies to Outlook.

#### Scenario: A cookie of the other host
- **WHEN** a request goes to `example-my.sharepoint.com` and a kept cookie was set for `example.sharepoint.com` only
- **THEN** the request does not carry that cookie

#### Scenario: An answer that redirects
- **WHEN** SharePoint answers a request with a redirect to any address
- **THEN** the sidecar does not follow it and sends no request there

### Requirement: SharePoint is renewed at the call that needs it
When a tool call finds the SharePoint session expired, the sidecar SHALL renew it from the kept sign-in, without the person, within the time a tool call has, and then make the call once more. It SHALL NOT renew in the background. A renewal that succeeded and is still refused SHALL be answered as an error, not renewed again.

#### Scenario: An expired session
- **WHEN** an agent lists a folder, SharePoint redirects to Microsoft's sign-in, and the kept sign-in is still valid
- **THEN** the session is renewed and the folder is listed in the same call

#### Scenario: No permission
- **WHEN** SharePoint refuses a listed site because the person has no access to it, and the session is valid
- **THEN** the tool says the person has no access, and no renewal runs

### Requirement: Outlook and SharePoint fail apart
A renewal Microsoft refuses for one SHALL NOT mark the other as expired. While one is renewed, a tool call of the other SHALL work with what it has, or wait for its turn within the call's time, and SHALL NOT be told that the person is signing in.

#### Scenario: SharePoint needs the person
- **WHEN** a SharePoint renewal meets a sign-in form
- **THEN** the SharePoint tools say to sign in again on the Outlook page, later SharePoint calls say so at once, and mail tools work, a mail renewal included

#### Scenario: Both need a renewal
- **WHEN** a mail tool finds Outlook's token expired while a SharePoint renewal is running
- **THEN** the mail tool waits, Outlook is renewed next, and the mail is read, or the answer says the sign-in browser is busy

### Requirement: What a SharePoint renewal refreshes is not lost
When Microsoft gives new sign-in cookies during a SharePoint sign-in or renewal, the sidecar SHALL keep them for later renewals of either service, only after SharePoint answered as the connected account and only while the connection is the one it started from.

#### Scenario: The person signs in as another account meanwhile
- **WHEN** the connection changes while a SharePoint renewal runs
- **THEN** neither the SharePoint cookies nor the sign-in cookies it got are stored

### Requirement: Turning off and disconnecting delete the session
Turning SharePoint off SHALL end a SharePoint sign-in or renewal under way and delete its cookies from memory and from the volume, leaving Outlook connected. Disconnecting on the page SHALL delete both.

#### Scenario: SharePoint is turned off
- **WHEN** the person turns SharePoint off
- **THEN** the volume holds no SharePoint cookie, the SharePoint tools are refused, and mail works

### Requirement: The sign-in browser reaches only the person's SharePoint
While SharePoint is on, the sign-in browser's proxy SHALL also allow the person's two SharePoint hosts, by their exact names. It SHALL NOT allow another tenant's host, and SHALL allow neither host while SharePoint is off.

#### Scenario: Another tenant
- **WHEN** SharePoint is on for `example.sharepoint.com` and a page in the sign-in browser opens `other.sharepoint.com`
- **THEN** the proxy refuses it

#### Scenario: SharePoint is off
- **WHEN** SharePoint is off and a page in the sign-in browser opens `example.sharepoint.com`
- **THEN** the proxy refuses it

### Requirement: The guide says what SharePoint access is
The user guide SHALL say that read-only is the sidecar's limit and not Microsoft's, that this way in does not go through the tenant's app consent and needs the IT department's agreement for a company account, that a tenant can refuse it, and that nothing checks the text inside a downloaded file.

#### Scenario: A person reads the security model
- **WHEN** a person reads the Outlook guide's security model
- **THEN** it states each of those four points in plain words
