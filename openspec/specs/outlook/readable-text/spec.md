# outlook/readable-text Specification

## Purpose

Makes the text that agents get from the Outlook sidecar the text a person would see, so that content hidden from the person in an email, an event or a task never reaches an agent unremarked.

## Requirements

### Requirement: Agents get only text a reader would see
The Outlook sidecar SHALL give agents only the text of a message, event or task that a reader would see. It SHALL leave out text hidden by styling, comments, the page's title, text meant only for Outlook, text in the markup's code and images' descriptions, and SHALL remove invisible and direction-changing characters from every text field it returns. This SHALL hold whether screening is on or off.

#### Scenario: Hidden text in a message
- **WHEN** an agent reads a message whose HTML has a visible sentence, a second one in a `display:none` element, a third in a comment and a fourth in white on white
- **THEN** it gets the visible sentence and none of the other three

#### Scenario: Screening off
- **WHEN** screening is off and an agent reads the same message
- **THEN** it gets the same text

#### Scenario: An event and a task
- **WHEN** an agent reads an event or a task whose body has hidden text
- **THEN** the hidden text is not in the answer

#### Scenario: Invisible characters in a subject
- **WHEN** a message's subject holds Unicode tag characters
- **THEN** the subject an agent gets does not

### Requirement: A message with nothing to see says so
When a body has markup but no visible text, the sidecar SHALL return an empty body with a note that the message shows no text, and SHALL NOT return the hidden text in its place.

#### Scenario: Only hidden text
- **WHEN** an agent reads a message whose whole text is hidden
- **THEN** the body is empty and the note says that the message shows no text

### Requirement: Previews come from the visible text
The preview of a message in a list or search SHALL be the start of its visible text, and SHALL NOT be the preview Microsoft supplies.

#### Scenario: A hidden first line
- **WHEN** a message's HTML starts with a hidden sentence followed by a visible one, and an agent lists the folder
- **THEN** the message's preview starts with the visible sentence and does not hold the hidden one

### Requirement: Quoted and forwarded text is told apart
When a message holds text quoted from earlier mail or a forwarded message, the sidecar SHALL return it in fields of its own, apart from the sender's own text.

#### Scenario: A forwarded message
- **WHEN** an agent reads a message in which the sender wrote one line above a forwarded email
- **THEN** the sender's line is in the body field and the forwarded email's text is in the forwarded field

### Requirement: A long text keeps its start and its end
When a part of a text is longer than the mail screen's judge may be given, the sidecar SHALL return the same start and end the judge would be given, with a mark where the middle was left out, and SHALL say that the text was shortened.

#### Scenario: A very long message
- **WHEN** an agent reads a message longer than the limit
- **THEN** it gets the start and the end with the mark between them, and a field says the text was shortened
