# outlook/settings-page Specification

## Purpose

How the Outlook page presents its settings so that a person can take them in without reading or scrolling through everything: which panels start open, what a collapsed panel says, and which explanations stay in view.

## Requirements

### Requirement: Panels start short
The Outlook page SHALL show, in this order: the connection with the sign-in hosts inside it, Email, Screen mail before agents read it, SharePoint, Teams chats and Planner. Each but the connection SHALL be collapsible by the person. Email SHALL start expanded; the sign-in hosts and the other panels SHALL start collapsed.

#### Scenario: Opening the page
- **WHEN** the person opens the Outlook page without a link into a panel, and no error is to be shown
- **THEN** the connection and Email are open, and every other panel shows only its header

#### Scenario: No sign-in hosts
- **WHEN** no host was refused or allowed
- **THEN** the page shows no sign-in hosts panel

### Requirement: A collapsed panel says how it stands
A collapsed panel SHALL show its title and, except Email, a short status: whether it is off, connecting or connected, and for Teams and Planner the level in force. The sign-in hosts SHALL show how many are to review or, when none is, how many are allowed. A status SHALL NOT claim more than agents can do now.

#### Scenario: Planner is connected
- **WHEN** Planner is connected at `edit` and its panel is collapsed
- **THEN** the header shows that it is connected and `edit`

#### Scenario: Teams can only read
- **WHEN** Teams is set to `self-messages` and the account gives no access to write
- **THEN** the header shows `readonly`

#### Scenario: Email is collapsed
- **WHEN** the person collapses Email
- **THEN** its header shows the title only

### Requirement: What needs the person stands out
A collapsed panel SHALL show a marked status, in words and not by colour alone, when agents can't use a service that is on until the person acts, when screening is on but not working, when mail or a page is withheld, and when an agent asked for a site that isn't listed. When several hold, the header SHALL show one, and a service that doesn't work SHALL come first.

#### Scenario: Withheld mail
- **WHEN** screening is on and three items are withheld
- **THEN** the collapsed panel shows "3 withheld", marked

#### Scenario: Two things at once
- **WHEN** screening is on, its model can't be reached and one item is withheld
- **THEN** the collapsed panel shows that screening isn't working

#### Scenario: Screening is off
- **WHEN** screening is off and items withheld earlier are still listed
- **THEN** the header shows "Off", not marked

### Requirement: SharePoint's status counts the hosts its sites need
SharePoint SHALL be marked as needing a sign-in only when a host that holds a listed site is not connected, or when no host is connected. The state of each host SHALL be shown inside the panel.

#### Scenario: A OneDrive nobody listed
- **WHEN** only `/sites/finance` is listed, sites are connected and OneDrive is not
- **THEN** the header shows SharePoint as connected, and the panel shows OneDrive as not connected

#### Scenario: A listed OneDrive
- **WHEN** `/personal/alfred` is listed and OneDrive is not connected
- **THEN** the header shows, marked, that a sign-in is needed

### Requirement: A panel opens where the person is led
A panel SHALL be open when the page is reached by a link or a save that leads into it, and when it holds an error about what the person just did. Every other panel SHALL start as usual.

#### Scenario: A withheld email's link
- **WHEN** the person follows the link an agent gave to the withheld items
- **THEN** the screening panel is open at those items

#### Scenario: Saving Planner
- **WHEN** the person saves Planner's level
- **THEN** the page comes back with Planner's panel open

#### Scenario: A refused SharePoint address
- **WHEN** the person saves a SharePoint address that is refused
- **THEN** SharePoint's panel is open, with the reason and what they typed

#### Scenario: Without the script
- **WHEN** the page's script doesn't run
- **THEN** every panel can still be opened by hand, and a panel with an error is open

### Requirement: A refused sign-in host is no alarm by itself
A host refused during a sign-in SHALL show as one to review, not marked. When a refused host stopped the last sign-in, the sign-in hosts SHALL be marked and open. Allowing that host, or starting a sign-in, SHALL end the mark.

#### Scenario: A sign-in that worked
- **WHEN** a sign-in succeeds while two hosts were refused
- **THEN** the collapsed sign-in hosts show "2 to review", not marked

#### Scenario: A company's own sign-in site
- **WHEN** a sign-in stops at `sso.example.com`, which was refused
- **THEN** the sign-in hosts are open and marked, with a way to allow that host

### Requirement: The Email panel names each level
The panel for mail, calendar and tasks SHALL be titled "Email", with "What agents may do" as the heading over the three levels, and each level SHALL keep its own label: Mail, Calendar and Tasks.

#### Scenario: Reading the levels
- **WHEN** the person opens the Email panel
- **THEN** each level is labelled with its service, under the heading "What agents may do"

### Requirement: An explanation may sit behind an information button
Where a requirement asks the page to say something, the page MAY hold it behind an information button beside the setting it is about. The button SHALL say what it explains to a screen reader, and SHALL open by click, tap and keyboard, never by pointing alone. A browser that can't open it SHALL show the text in place.

#### Scenario: On a phone
- **WHEN** the person taps the information button of the Teams panel
- **THEN** the page shows whose limits these are, that nothing checks chats and that a company account needs the IT department's agreement

#### Scenario: With the keyboard
- **WHEN** the person reaches the button with the keyboard, presses Enter and then Esc
- **THEN** the text opens and closes, and the focus is on the button

### Requirement: The points that decide a choice stay in view
Inside an open panel, these SHALL be in view without an information button: beside the button that connects Teams, what connecting lets agents read; that Teams shows an agent's messages as the person's own; that from `readonly` on agents read every plan the account can open; whose tasks each of Planner's levels can overwrite; and that `full` deletes for good.

#### Scenario: Before connecting Teams
- **WHEN** a mailbox is connected, Teams is off and its panel is open
- **THEN** the points under "Before you connect" are in view next to the button

#### Scenario: Choosing Planner's level
- **WHEN** Planner is connected and its panel is open
- **THEN** the line of `readonly` says that agents read every plan the account can open, and the line of `full` that a deletion can't be undone

### Requirement: A status holds no text from others
A status SHALL be made only of the page's own words, a level and numbers. It SHALL NOT hold a sender, a subject, a site, a host, a chat or a plan's name.

#### Scenario: A withheld email with a hostile subject
- **WHEN** a withheld email's subject holds text written to mislead
- **THEN** the panel's header shows only how many items are withheld
