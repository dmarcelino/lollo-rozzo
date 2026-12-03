# lollo-services/untrusted-text Specification

## Purpose
How the lollo sidecars clean text that comes from outside (mail headers, fetched fields, executor results, notification text) before it reaches a model prompt, a page, a notice or a log, so what the person reviews is what the model reads.

## Requirements

### Requirement: Invisible and direction-changing characters are dropped
The shared one-line cleaner SHALL drop Unicode tag characters (U+E0000 to U+E007F), bidirectional embeddings, overrides and isolates (U+202A to U+202E, U+2066 to U+2069), private-use characters and noncharacters, besides the control characters and line separators it already turns into spaces.

#### Scenario: Hidden tag text in a subject
- **WHEN** a mail subject is `Invoice 42` followed by a sentence written in tag characters
- **THEN** the cleaned subject is `Invoice 42`

#### Scenario: Right-to-left override
- **WHEN** a field holds U+202E before `txt.exe`
- **THEN** the cleaned text has no U+202E

### Requirement: Text in every script survives
The cleaner SHALL keep the zero-width joiner and non-joiner and the left-to-right, right-to-left and Arabic letter marks, which real names and subjects in Persian, Indic, Hebrew and Arabic need, and SHALL keep tag characters that form one of the subdivision flags Unicode recommends (England, Scotland, Wales); other runs of tag characters after a black flag SHALL be dropped, so a flag cannot carry hidden text.

#### Scenario: A Persian name
- **WHEN** a sender's name holds a zero-width non-joiner between two Persian letters
- **THEN** it is kept unchanged

#### Scenario: A Hebrew subject with a direction mark
- **WHEN** a subject mixes Hebrew and a number with a right-to-left mark
- **THEN** it is kept unchanged

#### Scenario: A subdivision flag
- **WHEN** a title holds the Scotland flag emoji (U+1F3F4 followed by tag characters and the cancel tag)
- **THEN** the flag is kept

### Requirement: Every sidecar uses the one cleaner
Every lollo sidecar that flattens outside text to one line SHALL do so through the shared cleaner, with no copy of its own that drops less.

#### Scenario: The browser's purpose and summaries
- **WHEN** an agent starts a browser task whose purpose holds tag characters
- **THEN** the purpose shown on the browser's page and in its audit log has none
