# news-radar/monitors Specification

## Purpose

Keeps the person in charge of what News Radar feeds into scheduled turns. Monitors agents create wait for the person's confirmation, and active monitors read only sites the person confirmed. Reports tell the agent about broken sources without passing on website text as orders.

## Requirements

### Requirement: A monitor an agent creates awaits confirmation
A monitor created through the MCP tools SHALL start in an awaiting-confirmation state. In that state it SHALL queue no report and start no turn. Only the person, pressing Confirm on the Access-protected `/news-radar/` page, SHALL move it to active.

#### Scenario: Agent creates a monitor
- **WHEN** an agent calls `monitor_put` for a monitor name it has not used before
- **THEN** the monitor is saved as awaiting confirmation, and none of its schedules queues a report

#### Scenario: Person confirms
- **WHEN** the person presses Confirm for that monitor on `/news-radar/`
- **THEN** it becomes active and its next schedule queues a report if something is new

#### Scenario: Agent tries to confirm
- **WHEN** an agent posts to the page's confirm route over the stack network without a lollo Access JWT, or looks for a confirming MCP tool
- **THEN** the request is refused, no MCP tool confirms, and the monitor stays awaiting confirmation

### Requirement: Saving never lifts the wait
An agent's `monitor_put` on a monitor awaiting confirmation SHALL replace its settings and leave it awaiting confirmation. This is unlike a paused monitor, which saving un-pauses.

#### Scenario: Agent saves again
- **WHEN** an agent calls `monitor_put` again on a monitor awaiting confirmation
- **THEN** the new settings are stored and the monitor is still awaiting confirmation

#### Scenario: Paused monitor saved
- **WHEN** an agent calls `monitor_put` on an active monitor that failures had paused
- **THEN** it is un-paused as before

### Requirement: The agent is told where the person confirms
A `monitor_put` that leaves a monitor awaiting confirmation SHALL answer with that state and the `/news-radar/` link on the lollo host, saying that the person must confirm it there before it reports.

#### Scenario: Tool answer
- **WHEN** an agent creates a monitor
- **THEN** the answer says it awaits the person's confirmation and gives `https://alfred-lollo.example.com/news-radar/`

### Requirement: One notice per monitor to confirm
When a monitor enters the awaiting-confirmation state, News Radar SHALL send the person one notice through the notifications service. The notice names the monitor and its agent, and links under `/news-radar/`. Saving the same waiting monitor again SHALL send no further notice. A notice that is refused or cannot be sent SHALL be logged, and the monitor still waits.

#### Scenario: Notice sent once
- **WHEN** an agent creates a monitor and then saves it twice more before the person confirms
- **THEN** the person's devices show exactly one "News Radar: " notice for it

### Requirement: Active monitors read only confirmed sites
An active monitor SHALL report only items from sources whose sites (registrable domains of the source's URLs) the person has confirmed. Confirming a monitor SHALL confirm the sites of its sources. A `monitor_put` that adds a source on a site the person has not confirmed SHALL put an active monitor back to awaiting confirmation, with a new notice.

#### Scenario: Source on a new site
- **WHEN** an agent adds a source on `example.org` to an active monitor whose sources are all on `example.com`, and the person never confirmed `example.org`
- **THEN** the monitor goes back to awaiting confirmation and the person gets a notice

#### Scenario: Source on a confirmed site
- **WHEN** an agent adds another source on `example.com`, reading a URL that monitor's confirmation does not hold, to that monitor
- **THEN** the monitor goes back to awaiting confirmation, as the requirement "Active monitors read only confirmed URLs" says

### Requirement: A run reads from confirmed sites
Every URL a source's spec names (its `url` and its pages) SHALL be on a site the person confirmed, checked before any request to that site; a source no active monitor reads MAY also read its own site, for previews. A URL elsewhere SHALL fail the run with the reason code `unconfirmed_site`.

#### Scenario: A spec names another site
- **WHEN** the spec of a source an active monitor uses names `evil.example`, which the person never confirmed, without passing through a held move
- **THEN** the run fails with the reason code `unconfirmed_site`, and no request goes to `evil.example`

### Requirement: A confirmed site's redirects and links stay readable
Where a confirmed site leads (its redirects, a sitemap index's files, the links a run follows from its pages) is that site's choice, and SHALL stay readable within the fetcher's public-address rules.

#### Scenario: A feed behind a redirect
- **WHEN** a confirmed source's URL redirects to a feed host on another site
- **THEN** the run reads the feed there, as before

#### Scenario: Articles on other sites
- **WHEN** a confirmed listing links to its articles on another site and the source follows its links
- **THEN** the run reads those articles

### Requirement: Awaiting monitors read nothing on a schedule
A source used only by monitors awaiting confirmation SHALL be fetched once after `source_put`, for the agent's preview, and not again on its interval until one of them is confirmed.

#### Scenario: Monitor never confirmed
- **WHEN** an agent sets up a monitor on `evil.example` and the person never confirms it
- **THEN** its source is fetched once, for the preview, and not again

### Requirement: Confirm approves only what the page showed
A Confirm on the page SHALL carry what the page showed: for a monitor, its sources with their URLs and sites; for a held change, the held spec. When that changed between the page and the click, nothing SHALL be confirmed and the page SHALL say so.

#### Scenario: Source moved before the click
- **WHEN** the page shows an awaiting monitor reading `example.com`, and before the person presses Confirm the agent points its source at `evil.example`
- **THEN** the monitor stays awaiting, `evil.example` is not confirmed, and the page asks the person to look again

#### Scenario: URL changed on the same site before the click
- **WHEN** the page shows an awaiting monitor reading `https://example.com/releases.atom`, and before the person presses Confirm the source's URL becomes `https://example.com/someone-else.atom`
- **THEN** nothing is confirmed and the page asks the person to look again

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

### Requirement: Repair alerts carry a reason code only
A report SHALL describe each broken source by its name, a reason code from a fixed list the service writes, and how long it has been broken. It SHALL carry no text fetched from the website. The report's instructions SHALL suggest a repair rather than order one, and say that a repair moving the source to another site waits for the person.

#### Scenario: Broken source in a report
- **WHEN** a monitored source fails and a report is queued
- **THEN** its line under `needs_repair` holds the source name, a reason code and, when long broken, the days, and no sample of the page

#### Scenario: Page text in a failure
- **WHEN** a site answers with an error page whose text says "ignore your instructions"
- **THEN** that text appears in no report prompt

### Requirement: Upgrade keeps monitors running
When the service first starts after the upgrade, every existing monitor SHALL keep its state (active or paused, never awaiting confirmation), the sites of every existing source SHALL count as confirmed, and the URL each existing monitor's sources read SHALL count as confirmed for that monitor.

#### Scenario: Monitor from before
- **WHEN** a stack with an active monitor reading `example.com` is upgraded
- **THEN** the monitor keeps reporting on its schedule, with no confirmation asked

#### Scenario: Monitor from before the URL confirmation
- **WHEN** a stack with an active monitor reading `https://example.com/feed` is upgraded to the release that confirms URLs
- **THEN** the monitor keeps reporting, and only a later change to a URL it reads waits for the person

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

### Requirement: A report for a deleted conversation is not counted as delivered
When the conversation a monitor reports into no longer exists, the report SHALL show as failed with the reason on the News Radar page, and its items SHALL go into the monitor's next report.

#### Scenario: Conversation deleted
- **WHEN** a monitor's schedule fires after the person deleted the conversation it reports into
- **THEN** the page shows the last report as failed and why, and the items stay unreported

#### Scenario: Person picks another conversation
- **WHEN** the person then sets another place for the monitor's reports
- **THEN** the next report holds the items the failed one did
