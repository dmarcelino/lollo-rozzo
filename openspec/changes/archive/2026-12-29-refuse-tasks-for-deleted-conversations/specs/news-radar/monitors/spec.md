## ADDED Requirements

### Requirement: A report for a deleted conversation is not counted as delivered
When the conversation a monitor reports into no longer exists, the report SHALL show as failed with the reason on the News Radar page, and its items SHALL go into the monitor's next report.

#### Scenario: Conversation deleted
- **WHEN** a monitor's schedule fires after the person deleted the conversation it reports into
- **THEN** the page shows the last report as failed and why, and the items stay unreported

#### Scenario: Person picks another conversation
- **WHEN** the person then sets another place for the monitor's reports
- **THEN** the next report holds the items the failed one did
