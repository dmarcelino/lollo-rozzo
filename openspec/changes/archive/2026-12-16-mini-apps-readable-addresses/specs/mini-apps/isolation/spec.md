# Spec Delta

## ADDED Requirements

### Requirement: App documents reach the browser unaltered
The service SHALL serve every app document with an instruction to intermediaries not to transform it, so that an email address in an app's HTML reaches the browser as the agent wrote it, whatever the zone's Email Address Obfuscation setting. This SHALL hold for every version, whenever it was saved, and the document SHALL still never be stored by a cache.

#### Scenario: Address typed into an app
- **WHEN** a person opens an app whose HTML holds `<p>Questions: hal@example.com</p>`, on a zone with Email Address Obfuscation on
- **THEN** the app shows `hal@example.com`, not `[email protected]`

#### Scenario: App saved before this change
- **WHEN** a person opens an app whose last version was saved before the stack was updated
- **THEN** its addresses show as written, with no new version saved

#### Scenario: The document's headers
- **WHEN** the shell's frame loads an app document
- **THEN** its `Cache-Control` header holds both `no-store` and `no-transform`
