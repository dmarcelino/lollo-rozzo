# Proposal

## Why

Since v0.57.3 a person can delete a conversation in Lettuce. A News Radar monitor or a Gmail trigger can still name it: letta-code accepts a task for any conversation id and drops the turn a minute later, or, until the app-server's next start, runs it in a conversation no device shows any more. Either way the sidecar was told the task was made, so it counted the report as delivered and the person never saw it. Lettuce also gives the id of a deleted conversation to a new one, which can be another agent's.

## What Changes

- Before the lollo executor makes a task for one conversation, it checks that Lettuce has not deleted it, that letta-code still has it, and that it is the named agent's. Otherwise it refuses the request with the reason.
- Nothing changes in the sidecars: a refused report shows as failed on the News Radar page, its items go into the next one, and a monitor refused repeatedly is paused; a refused run shows as failed on the Gmail triggers page.

## Capabilities

### New Capabilities
- `lollo-services/task-conversations`: which conversations the executor makes tasks for.

### Modified Capabilities
- `news-radar/monitors`: what happens to a report whose conversation is gone.

## Impact

- **Code:** `landing/executor/run.mjs` and its tests.
- **Docs:** the executor's, News Radar's and Gmail triggers' READMEs and guides, and the upstream seams (letta-code's conversation store, Lettuce's purge queue).
- **Out of scope:** a new conversation of the same agent that got a deleted one's id. The report shows there, so it is not lost. While Lettuce v0.68.2 still has that id in its purge queue the report is refused instead, rightly: Lettuce erases that conversation at its next start ([docs/operations.md](../../../../docs/operations.md)).
