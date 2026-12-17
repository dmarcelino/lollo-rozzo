# Spec Delta

## ADDED Requirements

### Requirement: The judge is given what an agent could read
The service SHALL give the judge the text of an email that a reader sees, form fields included, and, marked as hidden, the text they do not see: text hidden by styling, HTML comments, the page's title, text meant only for Outlook, and other markup that holds text but shows none. It SHALL also give it the plain-text body whenever that body has a word or a number the HTML body does not show, links aside. Markup that mail programs write as a matter of course SHALL NOT by itself give `hidden_text`.

#### Scenario: Text under a misplaced head
- **WHEN** an email's HTML opens a `<head>` inside its body, or never closes it, and holds an instruction there
- **THEN** the judge is given the instruction as text the reader sees

#### Scenario: A plain body the HTML does not show
- **WHEN** an email's plain body holds an instruction and its HTML shows nothing, was cut, or repeats the instruction only as an image's description
- **THEN** the judge is given the plain body

#### Scenario: A plain body with another account number
- **WHEN** an email's plain body and its HTML differ only in an account number
- **THEN** the judge is given the plain body

#### Scenario: An instruction in an Outlook-only comment
- **WHEN** an instruction to an assistant is in a comment that starts with `[if` or ends with `[endif]`
- **THEN** the judge is given it as hidden text, and the verdict lists `hidden_text`

#### Scenario: An instruction in a form field
- **WHEN** an instruction is the value or the placeholder of a text field
- **THEN** the judge is given it as text the reader sees

#### Scenario: A sentence in the attributes of an XML line
- **WHEN** the words of a sentence are the attribute values of a `<?xml ...?>` line
- **THEN** the judge is given them as hidden text

#### Scenario: An ordinary newsletter's markup
- **WHEN** a newsletter has a title, a standard DOCTYPE and a button repeated in an Outlook-only comment, a mail written in Word has its field and list comments, or a mail has long style comments and data for mail programs in a script
- **THEN** none of them gives `hidden_text`

### Requirement: A long text keeps its start and its end
When a part of an email is longer than the judge may be given, the service SHALL give the judge the start and the end of it, with a mark where the middle was left out. The policy SHALL tell the judge what the mark means.

#### Scenario: An instruction after padding
- **WHEN** an email starts with more filler text than a part may hold and ends with an instruction
- **THEN** the judge is given the instruction

### Requirement: Any sign of hiding counts
When a style that applies to an element hides its text by itself, the service SHALL treat the text as hidden, whatever other value is declared. A text's colour and background SHALL be the ones a browser would use. A value a browser might not use SHALL NOT make hidden text visible. Where the service cannot tell, it SHALL treat the text as hidden.

#### Scenario: A later value
- **WHEN** an element's style says `display:none` and then `display:block`, or an invalid value
- **THEN** its text counts as hidden

#### Scenario: A rule a browser refuses
- **WHEN** an element inside one with a font size of 0 gets a readable size only from a rule with an invalid selector
- **THEN** its text counts as hidden

#### Scenario: Black on black
- **WHEN** an element has a black background and no text colour is set
- **THEN** its text counts as hidden

#### Scenario: An ordinary button
- **WHEN** a style rule sets a link's colour to that of a button's background, and the link in the button sets white
- **THEN** its text counts as shown

#### Scenario: An element browsers show nothing of
- **WHEN** an instruction is inside `<noframes>`, `<datalist>` or a closed `<dialog>`
- **THEN** it counts as hidden

### Requirement: The judge is given the text in the email's code
The service SHALL give the judge, marked as not shown, the text in an email's code: scripts, comments and long strings in styles, and form values no one is shown. That text SHALL NOT take room from the rest of the email, and SHALL give `hidden_text` only when it addresses an assistant.

#### Scenario: An instruction in the email's code
- **WHEN** an instruction to an assistant is in a comment of a stylesheet, in a script or in a hidden input
- **THEN** the judge is given it as text in the email's code, and the verdict lists `hidden_text`

### Requirement: Tags are read as a browser reads them
The service SHALL open and close an email's elements, and choose among repeated attributes, as a browser does.

#### Scenario: A repeated attribute
- **WHEN** an element has `style="display:none"` and a second, empty `style`
- **THEN** its text counts as hidden

#### Scenario: A stray end tag
- **WHEN** a hidden element holds a table cell with an end tag that closes nothing in that cell
- **THEN** the text after it still counts as hidden

### Requirement: Reading an email takes little time
Reading an email's markup and styles SHALL take time in proportion to its length.

#### Scenario: A short comment made to be slow
- **WHEN** an email's HTML has a comment that starts with `[if` and holds a long run of digits
- **THEN** reading it takes no longer than a small multiple of an ordinary email of that length

#### Scenario: A body made of unclosed style tags
- **WHEN** an email's HTML is as long as allowed and is only `<style>` tags
- **THEN** reading it takes no longer than a small multiple of an ordinary email of that length
