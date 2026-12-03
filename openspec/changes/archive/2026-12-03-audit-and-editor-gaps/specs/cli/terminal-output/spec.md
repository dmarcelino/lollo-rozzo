# Spec Delta

## MODIFIED Requirements

### Requirement: Container-derived values are printed inert
When `lolloctl` puts a value read from a container into its own messages (agent names and ids, MCP server names, the lists it prints from them), it SHALL first replace every C0 control character, DEL, C1 control character and Unicode format character (category Cf: bidirectional overrides, isolates and marks, zero-width characters, the tag block and the rest) with a visible escape.

#### Scenario: An agent name with an escape sequence
- **WHEN** an agent is named `lucius` followed by ESC `[2K` and a fake instruction, and the operator runs `lolloctl toolbox alfred lucius`
- **THEN** the line naming the agent shows the escape as visible text (such as `\x1b[2K`), and no raw ESC byte reaches the terminal

#### Scenario: An MCP server name with a newline
- **WHEN** Settings -> MCP holds a server whose name contains a newline, and `lolloctl mcp alfred` reports it
- **THEN** the report stays on one line, with the newline shown as an escape

#### Scenario: Right-to-left override
- **WHEN** an agent's name contains U+202E
- **THEN** the printed name shows it as an escape, and the rest of the line is not reordered

#### Scenario: Ordinary non-ASCII text
- **WHEN** an agent is named `Lúcio Café`
- **THEN** it is printed unchanged

#### Scenario: Hidden tag text
- **WHEN** a skill's name is `notes` followed by tag characters that spell an instruction
- **THEN** the audit's report shows each tag character as an escape such as `\u{e0069}`

#### Scenario: A zero-width space
- **WHEN** an MCP server's name holds U+200B between two letters
- **THEN** the printed name shows `\u{200b}`
