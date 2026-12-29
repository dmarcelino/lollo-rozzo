# Proposal

## Why

Lettuce v0.61.0 and v0.62.0 added the `slack` and `whatsapp` profiles, which run in the same `channel-gateway` container as `telegram`. Moving to v0.68.2 makes them available to every stack. Their clients ignore the proxy as Telegram's does: behind `lollo-pipelock` Slack's Web API and its socket, and WhatsApp's, fail to resolve their hosts and pipelock logs nothing, while the same clients connect with a direct route (tested with the packages letta-code 0.34.121 installs). A stack with one of them and `lollo-pipelock` would start and never receive a message.

A linked WhatsApp device also keeps its keys in a new state folder, `state/whatsapp-auth`. Whoever holds them has the person's WhatsApp account, so a routine backup should not.

## What Changes

- `lolloctl profiles`, `up` and `check` refuse `slack` and `whatsapp` beside `lollo-pipelock`, as they refuse `telegram`, with one message that names every channel in the list.
- The missing-pipelock warning names the stack's channels, not only Telegram.
- `config.env.example` names all the profiles that cannot run beside `lollo-pipelock`.
- `backup` leaves out `state/whatsapp-auth`: after a restore the person links the device again. It keeps `state/purge-queue`, so a conversation deleted before the backup is still removed when the restored stack starts.

## Capabilities

### New Capabilities

None.

### Modified Capabilities
- `stack/agent-egress`: the refusal, the warning and the text beside the default list cover every messaging channel.
- `cli/backup-contents`: what a backup leaves out and keeps of the folders Lettuce added.

## Impact

- **Code:** `channel_profiles` and `profile_unmet` in `lib/common.sh`; `egress_summary` and `backup_stack` in `lolloctl`; their tests.
- **Docs:** the guides and READMEs that named only Telegram.
- **Out of scope:** making the clients follow the proxy, which is letta-code's to do (the egress gaps issue).
