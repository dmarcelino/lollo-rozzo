# vault-identity-logins Specification

## Purpose

How the vault presents an agent's request to share a login for the identity provider that signs the person in to their stack, so the person knows what that login unlocks before they approve it.

## Requirements

### Requirement: Approval warns on an identity-provider login
When an agent asks to share private fields of a login for a Google-family site that the vault does not refuse (its username is another account than the stack's people), the approval page SHALL show a warning that this login also signs in to every site that uses it, before the person decides. The person SHALL still be able to share it.

#### Scenario: Agent asks for a Google login
- **WHEN** an agent requests the password of a login whose website is `https://accounts.google.com/` and whose username is `lucius@example.com`, which is not in `ALLOWED_USERS`
- **THEN** the approval page shows the identity-provider warning above the "Share once" button

#### Scenario: Person shares it anyway
- **WHEN** the person presses "Share once" on that request
- **THEN** the fields are shared exactly as for any other login

#### Scenario: Ordinary login
- **WHEN** an agent requests the password of a login for `https://shop.test/`
- **THEN** no identity-provider warning is shown

### Requirement: Agents are not told about the warning
The identity-provider warning SHALL appear only on the person's pages. The vault's tool results SHALL not mention it, so an agent cannot word a request around it.

#### Scenario: Tool result
- **WHEN** an agent requests a Google login's password
- **THEN** the request's tool result is the same as for any other login

### Requirement: The person's own Google login is never shared with agents
The vault SHALL refuse agents the private fields of an admitted person's own sign-in, before asking the person and whatever "Agents may use it without asking" says: a login for a Google-family site whose normalised username is empty or in `ALLOWED_USERS`; a login with no website whose normalised username is in `ALLOWED_USERS`; or a secret whose notes or custom fields hold both a Google-family address and an `ALLOWED_USERS` address.

#### Scenario: The person's Gmail login
- **WHEN** `ALLOWED_USERS` holds `alfred@gmail.com` and an agent requests the password of a login for `https://accounts.google.com/` with username `Alfred@Gmail.com`
- **THEN** the request is refused, no approval is created and the person gets no approval notice

#### Scenario: Gmail address written another way
- **WHEN** the login's website is `https://mail.google.com/` and its username is `a.l.f.r.e.d+work@googlemail.com`
- **THEN** it is refused, since Gmail ignores dots and `+` suffixes and treats `googlemail.com` as `gmail.com`

#### Scenario: Other Google-family sites
- **WHEN** the login's website is `gmail.com`, `youtube.com` or `google.co.uk`, and its username is in `ALLOWED_USERS`
- **THEN** it is refused

#### Scenario: A Google login without a username
- **WHEN** the login's website is `https://accounts.google.com/` and it has no username
- **THEN** it is refused

#### Scenario: The person's address with no website
- **WHEN** a login has no website and its username is `hal@example.com`, which is in `ALLOWED_USERS`
- **THEN** it is refused, and adding the right website to the secret makes it shareable again if that site is not Google's

#### Scenario: A password-only login
- **WHEN** a login has neither a website nor a username, such as an API key or a Wi-Fi password
- **THEN** it is not refused, and a request for it asks the person as any other login

#### Scenario: The person's address on another site
- **WHEN** a login for `https://shop.test/` has the username `alfred@gmail.com`
- **THEN** it is shared as any other login

#### Scenario: A secure note with the Google password
- **WHEN** a secure note's text holds `accounts.google.com` and `alfred@gmail.com`
- **THEN** a request for its notes is refused

#### Scenario: Marked to share without asking
- **WHEN** the person turned on "Agents may use it without asking" for a field of such a secret
- **THEN** a request for that field is still refused, and nothing is shared

### Requirement: The refusal tells the agent what to do instead
The tool result of a refused request SHALL say that the vault never gives an agent the person's own Google sign-in, and that the agent should ask the person to sign in themselves in a browser hand-off. It SHALL not quote the secret's fields.

#### Scenario: Agent needs to sign in to Google in the browser
- **WHEN** an agent's request for the person's Google login is refused
- **THEN** the result tells it to request a hand-off so the person signs in in the live view

### Requirement: The person sees the refusal
The vault SHALL record each refusal in its audit log with the secret's name and the agent's stated purpose, and the secret's page SHALL say that agents never receive its private fields, so the person is not surprised by it.

#### Scenario: Audit page
- **WHEN** an agent's request for the person's Google login was refused
- **THEN** the vault's audit page lists the refusal with the secret's name

#### Scenario: Secret's page
- **WHEN** the person opens a secret the vault refuses to agents
- **THEN** its page says agents never receive its private fields and why
