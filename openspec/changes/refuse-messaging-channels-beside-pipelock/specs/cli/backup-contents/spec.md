## ADDED Requirements

### Requirement: Backups leave out a linked WhatsApp device's keys
`backup` SHALL leave out `state/whatsapp-auth`, in snapshot and `--compress` mode: its keys are the person's WhatsApp account. The guide SHALL say that the person links the device again after a restore.

#### Scenario: Linked device
- **GIVEN** alfred linked WhatsApp in Settings
- **WHEN** the operator backs alfred up
- **THEN** the backup holds nothing of `state/whatsapp-auth`

### Requirement: Backups keep the conversations waiting to be deleted
`backup` SHALL copy `state/purge-queue`, where Lettuce lists the conversations it removes from the disk at the app-server's next start.

#### Scenario: Deleted before the backup
- **GIVEN** alfred deleted a conversation and the stack was not restarted
- **WHEN** the operator backs alfred up, restores it and starts it
- **THEN** the app-server removes that conversation's transcript as it starts
