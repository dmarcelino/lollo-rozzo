# lollo-services/email-obfuscation Specification

## Purpose

How the lollo pages keep email addresses readable behind Cloudflare, whose Email Address Obfuscation would otherwise replace them with a placeholder that only a script the pages refuse can undo.

## Requirements

### Requirement: Every lollo page opts out of Email Address Obfuscation
Every HTML page a lollo service renders SHALL keep its whole body between Cloudflare's opt-out comments, `<!--email_off-->` as the body's first content and `<!--/email_off-->` as its last, so Cloudflare leaves every email address on the page as written and injects no decoder script, whatever the zone's setting.

#### Scenario: The signed-in footer
- **WHEN** `alfred@gmail.com` opens the landing page on a zone with Email Address Obfuscation on
- **THEN** the footer reads `Signed in as alfred@gmail.com`, not `Signed in as [email protected]`

#### Scenario: An address in a page's content
- **WHEN** a Gmail trigger's history lists a mail from `hal@example.com` on a zone with Email Address Obfuscation on
- **THEN** the page shows `hal@example.com`

#### Scenario: A refusal page
- **WHEN** a lollo service answers with its error page
- **THEN** that page's body is inside the opt-out comments too

#### Scenario: A zone with obfuscation off
- **WHEN** the zone has Email Address Obfuscation off
- **THEN** the pages look and behave as before; the comments are not shown

### Requirement: Rendered text cannot end the opt-out region
Text a page renders from outside the template (an email, a mail subject, a secret's name, an agent's or a site's text) SHALL be escaped so that it cannot close the opt-out region early or open a second one.

#### Scenario: A subject holding the closing comment
- **WHEN** a mail subject is `<!--/email_off-->contact hal@example.com`
- **THEN** the page shows that subject as text, the region still ends only before `</body>`, and the address in it is not obfuscated

### Requirement: A page without the opt-out fails the tests
The offline tests SHALL fail when any lollo page template that holds a `<body>` lacks either opt-out comment, or has them anywhere but around the whole body, so a new service or page cannot ship without it.

#### Scenario: A new service's page
- **WHEN** a new sidecar adds a `base.html` with a `<body>` and no `<!--email_off-->`
- **THEN** `tests/run.sh` fails and names that template
