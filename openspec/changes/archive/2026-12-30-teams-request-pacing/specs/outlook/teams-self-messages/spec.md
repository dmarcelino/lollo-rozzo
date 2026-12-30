# teams-self-messages Specification

## ADDED Requirements

### Requirement: No message is sent during a pause
After Microsoft Graph asked to slow down, `teams_message_user` SHALL send nothing until that time is over, SHALL say that nothing was sent and how long is left, and SHALL NOT send the message later by itself.

#### Scenario: A message during a pause
- **WHEN** Graph asked for a pause of 30 seconds and an agent writes to the person 10 seconds later
- **THEN** nothing is sent, and the answer says so and to try again in 20 seconds
