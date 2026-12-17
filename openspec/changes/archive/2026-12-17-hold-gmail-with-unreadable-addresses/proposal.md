# Proposal

## Why

The mail screen checks two things about an email's addresses: whether replies go to another domain, and whether Gmail verified the sender. Gmail triggers gives it one address for each, and an empty one when it can't read the header or finds more than one reply-to address. The screen then has nothing to check and reports nothing, so a sender can avoid both checks by writing the header oddly.

What that does today, with screening on and harmless text in the email:

| Email | Today |
|---|---|
| One reply-to address, at another domain | Held |
| Two reply-to addresses, one at another domain | **An agent starts** |
| A reply-to address that can't be read, such as `"pay me"@evil.example` | **An agent starts** |
| A sender that can't be read, such as `"accounts payable"@example.com` | No agent starts, but the email is not labelled or listed: the trigger only counts it as set aside |

## What Changes

- **Every reply-to address counts.** If any of them is at another domain than the sender's, the email is flagged, as with a single one.
- **A reply-to address that can't be read counts as a different one.**
- **A sender that can't be read counts as unverified.** The email is labelled `Lollo/Suspect` and listed under **Held for you** with its reason.
- **Releasing such an email starts its triggers.** Today a released email whose sender can't be read is set aside again on a trigger open to anyone, so **Release** does nothing.
- **An address may hold an apostrophe**, such as `o'brien@example.com`. It counted as unreadable before. The mail screen accepts it too.
- **No change** to the mail screen's checks, the shape of its API, the levels or the codes, or to mail the screen gave no answer for. With screening off, the only change is that a From header over 8 KB counts as unreadable.

## Capabilities

### New Capabilities

None.

### Modified Capabilities
- `gmail-triggers/mail-screening`: adds how unreadable senders and reply-to addresses are judged, and what releasing mail from an unreadable sender does. The capability comes from `screen-mail-for-injection`, which is not archived yet.

## Impact

- **Code:** `matcher.py`, `screening.py`, `poller.py` and `store.py` in `gmail-triggers/src/gmail_triggers/`, the address pattern in `lollo-common/src/lollo_common/mailscreen.py`, and their tests.
- **People:** a few more harmless emails may wait for release, such as mail from a ticket system that asks for replies at two domains.
- **Operations:** the address pattern is in `lollo-common`, so every image built with it changes, the vault's among them: the update locks each vault once, and its owner unlocks it.
- **Docs:** `docs/gmail-triggers.md`, `gmail-triggers/README.md`.
- **Out of scope:** the Outlook sidecar, on another branch. It already checks every reply-to address it can read and withholds mail whose sender it can't, but it ignores a reply-to address it can't read. That needs a fix of its own there.
