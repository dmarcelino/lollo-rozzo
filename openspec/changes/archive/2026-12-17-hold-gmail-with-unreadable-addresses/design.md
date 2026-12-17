# Design

## Context

See proposal.md for what goes wrong. `screen_request` (`screening.py`) builds the request. A `ScreenRequest` holds one `sender` and one `reply_to`, each a plain address or empty. The screen reports `reply_to_differs` and `sender_unverified` only when the addresses they need are there.

Triggers with a sender list never match an unreadable sender. On an "anyone" rule, `screen_new_senders` (`triggers.py`) always sets such mail aside, since a sender it can't name can't be counted. Released mail meets that check too (`Store._queue_runs` queues it as `TO_CHECK`), so it is set aside again. A probe against the current code confirmed this.

## Goals / Non-Goals

**Goals:**
- An odd header never gets an email a better verdict than a plain one.
- Only the Gmail triggers image changes. (Given up during implementation, for the apostrophe: see the end.)

**Non-Goals:**
- Reading more kinds of addresses. `ADDRESS` stays strict, since rules, trust and the request all rely on it.
- Changing how unreadable senders are treated with screening off.

## Decisions

### D1. Gmail triggers adds the codes the screen can't give
After the screen answers, Gmail triggers adds `sender_unverified` when the message has no readable sender, and `reply_to_differs` when a reply-to can't be read. A `clean` level becomes `suspect`; `suspect` and `high` stay. This gives the level the screen would have given: both codes are weak, so they reach `suspect` and never `high`.

The codes are added before the verdict is stored, so the label, the hold, the page, the notice and the agent's request all follow from it. No answer stays no answer ("Screening never stops mail"). `NOT_SCREENED` also stays as it is: it already means `suspect`, and is recognised by having no codes.

*Alternatives:*
- **New request fields that say "unreadable".** Cleaner, but it changes `/screen/v1/`, the screen and `lollo-common`, and so every lollo image: updating would lock every vault.
- **The screen flags any request without a sender.** Outlook sends invitations and tasks with no sender on purpose, so all of them would be flagged.

### D2. The screen gets the reply-to furthest from the sender
Each reply-to header is read with `sender_address`, as today. If that gives nothing, it is split with `getaddresses` and each part is read the same way. A part that gives no address makes the reply-to unreadable (D1). A header with only spaces is skipped.

Of the addresses that were read, the request carries the one that shares the fewest domain labels with the sender, counted from the right. If any of them is at another registrable domain, that one is too, so the screen's own comparison finds it. Outlook's `_reply_to` picks the same way.

*Why not compare here:* `registrable_domain` belongs to the screen, and two copies could come to disagree.

### D3. Mail the person released runs, also without a readable sender
`_queue_runs` is called only when the person releases one email. For one with no readable sender it queues the runs as ready to send, not as `TO_CHECK`. The hourly limit still applies.

The new-sender check limits how many strangers can start runs without the person. Here the person has seen the email and its reason, and chose it. The guide already says that **Release** runs the triggers.

*Alternative:* leave it set aside. With D1 more such emails are listed, each with a **Release** button that does nothing.

## Risks / Trade-offs

- **[More harmless mail is held]** → Only with screening on, and it is released with one click. Mail from trusted senders is labelled but never held.
- **[A display name makes Python's strict parser refuse a header]** → A header with one address is read as today, first. Only a header that today gives nothing is split.
- **[A very long header]** → `getaddresses` read 16,000 addresses in 0.04 seconds here. A test holds it to linear growth.
- **[Mail flagged before the update]** → Stored verdicts don't change; only mail screened after it is read the new way.

## Migration Plan

Release with the next build. Every service built with `lollo-common` is recreated, which locks each vault once. To roll back, go back to the earlier build: no stored data changes shape.

## Decisions during implementation

- **A header Python's parser gives up on is read as no address.** About 1,000 nested groups (`:::...`) in one header raise `RecursionError`. Before this change, with screening on, such a Reply-To made every poll fail from then on, and such a From left the email unscreened. The specs count both as unreadable, so `sender_address` in `matcher.py`, a file the proposal doesn't list, now returns "" for them. *Side effect with screening off:* mail with such a From is now set aside and counted on an "anyone" rule, like any unreadable sender, instead of being skipped with an error in the log. It starts no agent either way.
- **Empty domain labels are left out when comparing (D2).** The screen ignores them, so counting them would let `x@example..com` hide an address at another `.com` domain. On a tie the longer domain is sent, which covers a sender at a bare suffix such as `co.uk`. Checked against the screen's own `registrable_domain` with 300,000 random cases: no difference.
- **A part of a reply-to is checked against `ADDRESS` without parsing it again (D2).** `getaddresses` has already parsed it, and the reading is the same.
- **A display name with a comma outside quotes is flagged.** In `Doe, J <a@example.com>` the part `Doe` is no address, so D2 makes the reply-to unreadable. Before, the whole header was read as none.
- **A list the strict parser refuses is read leniently (D2).** Python refuses a whole header for a stray comma, a `;` or an unquoted address used as a name, which flagged harmless mail at the sender's own domain, against the spec. The lenient parser can lose an address (`hal@example.com<@pay@evil.example`), so its reading counts only when every `@` in the header is in an address it found. A header read as one address, or as a list by the strict parser, gets a similar check that also counts names and comments; empty parts (`,,`) are skipped. In about 350,000 random headers holding another domain's address, it went unseen only as a quoted name or in a comment.
- **A From over 8 KB, or reply-to headers over 8 KB together, are unreadable without being parsed.** This corrects the risk about very long headers above: `getaddresses` is linear for a plain list, but quadratic for a group (`g:a@b.example,...`), about 8 seconds for 437 KB. The limit on From also applies with screening off; the user chose this, since a stranger could otherwise stall every check.
- **A reply-to refused only for its name is judged by its domain.** `ADDRESS` takes at most 64 characters before the `@`, so a ticket system's long reply address at the sender's own domain was flagged. The user chose to compare the domain, and the spec now says so. The request can't hold such an address, so it carries `reply-to@` and the real domain. A name with quotes or other special characters still makes the address unreadable, since it can hide a second one.
- **`ADDRESS` takes an apostrophe.** `o'brien@example.com` is an ordinary address, but counted as unreadable, so this change would have held every email from such a sender, and the person couldn't list it. An apostrophe has no special meaning in an address header, so it can't hide a second address. The pattern is in `matcher.py` and in `lollo_common.mailscreen`, and both must be the same. The user chose this knowing that `lollo-common` is in almost every image, so the update locks each vault once. D1's rejected alternatives still hold: they would have changed the API's shape or flagged Outlook's items.
