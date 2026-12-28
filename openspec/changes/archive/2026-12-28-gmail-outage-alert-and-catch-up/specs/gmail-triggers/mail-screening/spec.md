# Spec Delta

## MODIFIED Requirements

### Requirement: Screening is the person's switch
The Gmail triggers page SHALL have a screening switch, off by default, that only the signed-in person can change. With it off, Gmail triggers SHALL read message metadata only, as before this change. The page SHALL refuse to turn it on while the mail screen reports no configured model, and SHALL say why.

#### Scenario: Switch off
- **WHEN** screening is off and mail arrives, or mail from an outage is caught up
- **THEN** Gmail triggers asks Gmail only for history, message ids, labels, headers and arrival times, and calls no screen

#### Scenario: No model configured
- **WHEN** the person tries to turn screening on and the operator has configured no model
- **THEN** the switch stays off and the page says the operator must set the mail screen's model
