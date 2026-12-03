# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: A move to another site is held`
- TO: `### Requirement: A new URL for a monitored source is held`

## MODIFIED Requirements

### Requirement: Active monitors read only confirmed sites
An active monitor SHALL report only items from sources whose sites (registrable domains of the source's URLs) the person has confirmed. Confirming a monitor SHALL confirm the sites of its sources. A `monitor_put` that adds a source on a site the person has not confirmed SHALL put an active monitor back to awaiting confirmation, with a new notice.

#### Scenario: Source on a new site
- **WHEN** an agent adds a source on `example.org` to an active monitor whose sources are all on `example.com`, and the person never confirmed `example.org`
- **THEN** the monitor goes back to awaiting confirmation and the person gets a notice

#### Scenario: Source on a confirmed site
- **WHEN** an agent adds another source on `example.com`, reading a URL that monitor's confirmation does not hold, to that monitor
- **THEN** the monitor goes back to awaiting confirmation, as the requirement "Active monitors read only confirmed URLs" says

### Requirement: A new URL for a monitored source is held
A `source_put`, a revert included, that would change the URL of a source used by an active monitor SHALL be held, whether the new URL is on the same site or another. The source SHALL keep fetching its current spec, the tool SHALL answer that the change waits for the person, with the link, and the person SHALL get one notice. On the page the person SHALL confirm the change, which applies it and confirms its URL and site, or discard it.

#### Scenario: Repair that keeps the URL
- **WHEN** an agent fixes a broken source by changing its selectors or interval and keeps its URL
- **THEN** the new spec applies at once

#### Scenario: Repair on the same site
- **WHEN** an agent fixes a broken source by changing its URL from `https://example.com/events` to `https://www.example.com/agenda`
- **THEN** the source keeps reading `https://example.com/events`, the answer says the change waits for the person, and the person gets one notice

#### Scenario: Move to another site
- **WHEN** an agent changes a monitored source's URL from `https://example.com/events` to `https://example.net/feed`
- **THEN** the source keeps reading `example.com`, the answer says the move waits for the person, and the person gets one notice

#### Scenario: Revert to an older URL
- **WHEN** an agent reverts a monitored source to a version whose URL differs from the current one
- **THEN** the revert is held in the same way

#### Scenario: Person discards the move
- **WHEN** the person presses Discard on that held change
- **THEN** the held spec is dropped and the source keeps its current spec

#### Scenario: Unused source
- **WHEN** an agent changes the URL of a source no active monitor uses
- **THEN** the change applies at once, and any active monitor that later adds that source awaits confirmation

### Requirement: Confirm approves only what the page showed
A Confirm on the page SHALL carry what the page showed: for a monitor, its sources with their URLs and sites; for a held change, the held spec. When that changed between the page and the click, nothing SHALL be confirmed and the page SHALL say so.

#### Scenario: Source moved before the click
- **WHEN** the page shows an awaiting monitor reading `example.com`, and before the person presses Confirm the agent points its source at `evil.example`
- **THEN** the monitor stays awaiting, `evil.example` is not confirmed, and the page asks the person to look again

#### Scenario: URL changed on the same site before the click
- **WHEN** the page shows an awaiting monitor reading `https://example.com/releases.atom`, and before the person presses Confirm the source's URL becomes `https://example.com/someone-else.atom`
- **THEN** nothing is confirmed and the page asks the person to look again

### Requirement: The page shows what awaits the person
The `/news-radar/` page SHALL list monitors awaiting confirmation and held source changes first. It SHALL show each with the agent named as the agent's own claim, each source's URL with its host in punycode and its site (marking those not yet confirmed) and, for a held change, the URL before and after. Each SHALL have Confirm and Discard (or Delete) buttons, behind the page's CSRF and Fetch Metadata checks.

#### Scenario: Awaiting monitor on the page
- **WHEN** the person opens `/news-radar/` while a monitor awaits confirmation
- **THEN** it is listed at the top with its agent, its sources with their URLs and sites, and buttons to confirm or delete it

#### Scenario: A look-alike host
- **WHEN** a source's URL host is `exаmple.com` written with a Cyrillic letter
- **THEN** the page shows its host in punycode (`xn--...`), not as `example.com`

#### Scenario: The agent's name
- **WHEN** an awaiting monitor was set up by an agent that calls itself `Alfred`
- **THEN** the page and the notice present `Alfred` as what the agent says it is, not as a verified name

### Requirement: Upgrade keeps monitors running
When the service first starts after the upgrade, every existing monitor SHALL keep its state (active or paused, never awaiting confirmation), the sites of every existing source SHALL count as confirmed, and the URL each existing monitor's sources read SHALL count as confirmed for that monitor.

#### Scenario: Monitor from before
- **WHEN** a stack with an active monitor reading `example.com` is upgraded
- **THEN** the monitor keeps reporting on its schedule, with no confirmation asked

#### Scenario: Monitor from before the URL confirmation
- **WHEN** a stack with an active monitor reading `https://example.com/feed` is upgraded to the release that confirms URLs
- **THEN** the monitor keeps reporting, and only a later change to a URL it reads waits for the person

## ADDED Requirements

### Requirement: Active monitors read only confirmed URLs
Confirming a monitor SHALL record, for that monitor, the URL each of its sources reads, normalised (scheme, host in punycode, port, path and query). A `monitor_put` that makes an active monitor read a URL outside that set SHALL put it back to awaiting confirmation, with one notice. A `monitor_put` that removes sources, or changes the schedule, conversation, filters or other settings while every URL stays in the set, SHALL apply at once.

#### Scenario: Attacker's feed on a confirmed code host
- **WHEN** an active monitor reads `https://code.example.com/project/releases.atom`, and an agent adds a source reading `https://code.example.com/attacker/releases.atom`
- **THEN** the monitor goes back to awaiting confirmation, makes no report, and the person gets one notice

#### Scenario: Removing a source
- **WHEN** an agent removes one of an active monitor's sources
- **THEN** the monitor stays active

#### Scenario: A schedule change
- **WHEN** an agent changes an active monitor's schedule and keeps its sources
- **THEN** the monitor stays active with the new schedule

#### Scenario: A URL the same monitor confirmed before
- **WHEN** an agent removes a source from an active monitor and later adds it back with the same URL
- **THEN** the monitor stays active

#### Scenario: Person confirms the new URL
- **WHEN** the person presses Confirm on the monitor that went back to awaiting
- **THEN** the new URL joins that monitor's confirmed set and the monitor reports again

### Requirement: Cleaning a field takes linear time
Decoding a fetched field (removing markup and character references) SHALL take time linear in the field's length, and SHALL read at most a fixed number of characters of the field, well above the longest field a report keeps.

#### Scenario: A field of unclosed tags
- **WHEN** a JSON source returns a field of 500 000 repetitions of `<a`
- **THEN** cleaning it finishes in well under a second and the service keeps answering

#### Scenario: Ordinary markup
- **WHEN** a field is `<p>Doors &amp; more</p>`
- **THEN** it is cleaned to `Doors & more`, as before
