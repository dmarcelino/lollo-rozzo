# Spec Delta

## ADDED Requirements

### Requirement: The skill teaches how to show an email address
The skill SHALL tell agents to write an email address in an app normally, as text the person can select, with no opt-out comment, entity or spelled-out form. It SHALL say that a `mailto:` link opens no email and closes the app.

#### Scenario: App with a contact
- **WHEN** a person asks their agent for an app that shows whom to write to
- **THEN** the skill has the agent put the address in the page as plain text, not as a `mailto:` link, and add nothing to protect it from rewriting

### Requirement: Saves warn about mailto links
The save warnings SHALL cover a `mailto:` address in an `href`, in the page's markup or set by its script. The sentence SHALL say that the link opens no email and closes the app, and to show the address as text. Text that only mentions `mailto:` or an email address SHALL give no warning.

#### Scenario: Link in the markup
- **WHEN** an agent saves HTML with `<a href="mailto:hal@example.com">`
- **THEN** the version is saved, and `warnings` holds the sentence about `mailto:` links

#### Scenario: Link built by a script
- **WHEN** an agent saves HTML whose script holds an htm template with `href=${"mailto:" + person.email}`
- **THEN** `warnings` holds the same sentence, once

#### Scenario: Address as text
- **WHEN** an agent saves HTML with `<p>Write to hal@example.com (no mailto: link here)</p>`
- **THEN** `warnings` is an empty list
