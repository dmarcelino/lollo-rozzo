# Spec Delta

## MODIFIED Requirements

### Requirement: The skill teaches the format and the limits
A skill installed by `lolloctl skills` SHALL teach the one-file format, the SDK, the three scopes, the migration steps, reading both data shapes when no step fits, that the person publishes, shares, restores and deletes on the page, and what fails in the sandbox and how to catch it before a save. It SHALL teach `each` for apps where every person gives their own answer, which viewers can then give, and that `each` shows its authors' emails to everyone with access, which the agent tells the person. It SHALL ship a worked example app and a checker for an app's scripts in its folder. Its text SHALL stay generic.

#### Scenario: Agent builds an app
- **WHEN** a person asks their agent for a shopping list app
- **THEN** the agent follows the skill: one HTML file, data through the SDK in `shared`, and the URL given to the person

#### Scenario: Agent reads the skill before an app
- **WHEN** an agent loads the skill
- **THEN** it learns to tell people apart by `whoami().email` or `each`'s `by`, never by a name they type; that `alert`, `confirm` and `prompt` do nothing (`confirm` returns `false`); that there is no live sync; that editors can change or delete everyone's `shared` data, which it tells the person before they share with editors; to check the app's scripts before every save with the skill's checker, which parses each as the browser will; and to fix the save's warnings

#### Scenario: Agent builds a poll for friends
- **WHEN** a person asks their agent for an app where each friend marks their own answers
- **THEN** the skill points the agent to the worked example, which keeps each person's answer in `each` under the id `me`, and the agent tells the person that friends can answer as viewers and will see each other's email addresses

#### Scenario: Example installed
- **WHEN** an operator runs `lolloctl skills alfred`
- **THEN** the stack's `mini-apps` skill folder holds `SKILL.md`, `check-app.mjs` and `examples/rsvp.html`
