# Proposal

## Why

Anyone who can send the person mail can put text in front of an agent that reads Outlook. Today the sidecar hands agents every message with its tags stripped and a note that the text is untrusted, so even text the person cannot see (white on white, `display:none`, a comment) reaches the agent. The mail screen built for Gmail triggers now exists, with its text extraction shared in `lollo-common`. Outlook can use it better than Gmail can: the sidecar is the agents' MCP route to this mailbox, so it can withhold a flagged email when an agent asks for it.

Detection is imperfect. This lowers the chance that an agent reads an injected email; it is not a boundary.

## What Changes

- **Agents get only text a reader would see.** This holds with screening on or off. Hidden text is left out of messages, events and tasks, and the preview in lists is made from the visible text instead of Microsoft's. A very long text keeps its start and its end, within the limits the mail screen's judge has. Quoted and forwarded text comes in fields of its own.
- **Screening in the Outlook sidecar, switched on and off by the person** on the Outlook page, off by default. With it on, the sidecar asks `lollo-mail-screen` about each email before an agent gets its subject or text, in single reads, lists and searches.
- **What an agent gets follows the verdict and the sender:**
  - *Clean:* the visible text, strangers' included.
  - *Suspect or high, from a stranger:* withheld. The agent gets the sender, the date, the reason codes and where the person can release it, never the subject or the text. Its attachments and its reply and forward drafts are refused too.
  - *Suspect or high, from a trusted sender:* delivered with the level and the reason codes.
  - *No full verdict* (the screen down, late or over its daily cap): delivered marked `unscreened`, unless the fixed checks found something.
- **The person releases withheld mail** on the Outlook page, which lists it. No MCP tool can release, list trusted senders or change the switch.
- **Trusted senders** are exact addresses: the person's own and a list they keep on the page. They count only when Exchange's sender check passed.
- **Invitations are screened like mail**, without a sender check. An organizer can't be confirmed, so a flagged invitation is always withheld. Its time stays visible.
- **Tasks are not screened.** Those Outlook makes from flagged mail are returned without title or text, since both come from the email; agents read the message instead.
- **Outlook becomes the mail screen's second caller**, with its own token. The service's behaviour does not change.

## Capabilities

### New Capabilities
- `outlook/readable-text`: what text of a message, event or task an agent gets from the Outlook sidecar, whatever the screening switch says.
- `outlook/mail-screening`: screening in the Outlook sidecar. Covers the switch, what is screened and when, trusted senders, withheld and released mail, invitations, failures, and what is kept and logged.

### Modified Capabilities
- `mail-screen/verdicts`: the service also runs with `lollo-outlook`, and Outlook is a caller with a token of its own. The capability is added by `screen-mail-for-injection`, which is archived first.

## Impact

- **Code:**
  - `outlook/`: the text helpers and every read tool in `mcp_tools.py`, the Graph calls (headers, attachment names), a screening module with its store, new page sections and routes.
  - `lollo-common/`: the client of the mail screen moves here from `gmail-triggers/`, and the rule for what a reader-facing caller does with a verdict is added beside the Gmail one.
  - `compose/outlook.yml`, `compose/mail-screen.yml`, `lib/common.sh` (`SCREEN_SOURCES`) and their tests.
- **Tool results change:** `read_message`, `read_event`, `read_task` and the lists gain fields, and `body` no longer holds quoted or forwarded text.
- **Operations:**
  - The first `up` after the upgrade makes `SCREEN_TOKEN_OUTLOOK` and recreates `lollo-outlook`, and `lollo-mail-screen` where it runs. The change to `lollo-common` rebuilds every lollo image, so the vault is recreated and locked once.
  - With screening on, every email an agent lists or reads goes to the operator's model. For a work mailbox the operator needs a local model or one the company allows.
- **People:** a switch, a trusted-sender list and a list of withheld mail on the Outlook page. On the public test sets about 9% of harmless mail was flagged, newsletters more often, so strangers' mail sometimes needs a release.
- **Docs:** `docs/outlook.md`, `docs/architecture.md`, ARCHITECTURE.md, the `outlook/`, `mail-screen/`, `lollo-common/` and `compose/` READMEs, the Outlook and Mail screen lines of AGENTS.md, the diagrams (`lollo-rozzo-overview` included), and the `handling-flagged-mail` skill.
- **Out of scope:**
  - The contents of attachments. Their names and types are screened.
  - Labelling, moving or deleting anything in the mailbox.
  - Notices to the person's devices about withheld mail.
  - Other ways to the same mailbox, such as a browser session or another MCP server.
