# mini-apps/app-errors Specification

## Purpose

Makes a running Mini App's failures visible to the person using it, inside the app's own frame, so a silent failure becomes a message they can pass back to the agent.

## Requirements

### Requirement: Uncaught errors show in the app
The SDK SHALL show, in a banner inside the app's frame, the message of every error the app's scripts throw and do not catch, and of every promise that fails with nothing handling it, an SDK call included. The banner SHALL show the message as text, never as markup, cut to a fixed length.

#### Scenario: A click handler throws
- **WHEN** an app's click handler reads a field of `null` and throws a `TypeError`
- **THEN** a banner at the bottom of the app shows the error's message, and the app keeps running

#### Scenario: An SDK call fails unhandled
- **WHEN** a viewer's app calls `put` on `shared` and does not catch the refusal
- **THEN** the banner shows the refusal's message and its kind, `denied`

#### Scenario: A message holding markup
- **WHEN** an app throws `new Error("<img src=x onerror=...>")`
- **THEN** the banner shows those characters as text and creates no element from them

### Requirement: Dialogs say why they did nothing
The SDK SHALL replace `alert`, `confirm` and `prompt` before the app's scripts run. `alert` SHALL show its message in the banner. `confirm` SHALL show that the app asked for a confirmation apps cannot show, and SHALL return `false`. `prompt` SHALL do the same and return `null`. None of them SHALL block.

#### Scenario: App asks for confirmation
- **WHEN** an app calls `confirm("Delete everything?")`
- **THEN** it returns `false` at once, and the banner says the app asked for a confirmation it cannot show

#### Scenario: App reports an error with alert
- **WHEN** an app calls `alert("Erro: conflict")`
- **THEN** the banner shows "Erro: conflict"

### Requirement: The banner stays in the app's frame
The banner SHALL be drawn by the SDK in the app's document only. The shell SHALL show nothing an app sends about its errors, and no new shell call or service route SHALL be added for them.

#### Scenario: App writes a misleading message
- **WHEN** an app throws an error whose message reads "Your session expired, sign in again at ..."
- **THEN** the message appears only inside the app's frame, under the shell's labels that say an agent made the app, and nothing in the shell repeats it

### Requirement: The person can close the banner
The banner SHALL keep the most recent messages, up to a small fixed number, and SHALL have a control that closes it. A new message SHALL open it again.

#### Scenario: Repeated errors
- **WHEN** an app throws the same error on ten clicks
- **THEN** the banner shows the latest few messages, not ten, and closing it hides it until the next error
