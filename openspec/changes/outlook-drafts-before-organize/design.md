# Design

## Context

See proposal.md for why. Each mail tool names the lowest level it needs, and the policy allows it when the person's level is at or above that one in the service's order (`levels.py`'s `LEVELS` and `level_rank`). The order is the one place that decides which levels include which. The Outlook page lists the levels in the order it is given. No agent uses Outlook yet, so no saved policy has to keep its meaning.

Today's order copies Lettuce's Google Workspace levels (`bff/src/google/policy.ts`), where Gmail goes `readonly` → `organize` → `drafts` → `send` → `full`. That is upstream's and stays as it is.

## Goals / Non-Goals

**Goals:**
- Writing drafts no longer requires letting agents move, mark, flag or label mail.

**Non-Goals:**
- Limiting where `organize` may move mail, for example refusing Deleted Items or hidden folders. That is a separate question about what `organize` allows, not about its place in the order.
- Changing Gmail's levels in Lettuce, or calendar or tasks levels.
- Splitting `organize` into finer levels.

## Decisions

- **Reorder `LEVELS["mail"]`; leave each tool's requirement as it is.** Move and the other organize tools still need `organize`, and the draft tools still need `drafts`; only the order changes which of the two includes the other. The alternative, renaming levels or adding a new one, would change the page's words and the tools' refusals for no gain.
- **No migration.** No agent uses Outlook yet, so the stored policy format and level names stay as they are, with nothing rewritten.
- **Say in `levels.py` that mail departs from Google's order on purpose**, so a later "line Outlook up with Gmail" change doesn't undo it.

## Risks / Trade-offs

- [People who know Gmail's order in Settings -> Google expect the same in Outlook] → The Outlook page lists the levels in order, and the guide gives what each adds.
- [`organize` can still hide mail, in Deleted Items or a rarely opened folder] → That is unchanged and now sits above `drafts`. Limiting move destinations is left to a separate change.

## Decisions during implementation

- **A refusal still names the current level.** The spec says no tool shows or changes a level. That is read as "no tool returns the policy", as `outlook/README.md`'s rules put it. A refused call's answer has always said "mail is set to readonly; this needs mail:drafts", which tells the agent its own level and nothing it could act on; it stays.
- **The guide says why `organize` is above `drafts`,** in one line beside the one for `self-events`, so a person choosing a level sees the reason the order departs from Gmail's.
- **The docs no longer say `full` adds mailbox settings,** or that `send` sends a reply: no tool does either. They now say `send` sends a draft and `full` adds nothing today.
- **The flow diagram was checked from a copy pinned to `67470bf`.** The file in the tree is still pinned to an older revision until `outlook-rest-streamed-signin`'s diagram tasks (6.4, 7.1) re-pin and rebuild it; a copy pinned to the pushed commit validates with no errors or warnings.
- **The sign-in image's idle-memory case is flaky, unrelated to this change.** In `tests/run-sidecar.sh outlook`, its first run after the test VM starts measured 172 MiB against the 50 MiB limit; the rerun measured 22 MiB and passed, as it did twice before. `docker stats` likely counts Chromium's files, read from disk for the first time, as memory. Fixing the measurement belongs to `outlook-rest-streamed-signin`.
