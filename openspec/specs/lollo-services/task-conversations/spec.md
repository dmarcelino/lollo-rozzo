# lollo-services/task-conversations Specification

## Purpose
Which conversations the lollo executor makes tasks for, so that a report or a triggered run never disappears into a conversation nobody can open.

## Requirements

### Requirement: Tasks go only to a conversation that exists
The executor SHALL refuse a request that names a conversation when Lettuce has queued that conversation for deletion, when letta-code's store no longer holds it, or when it belongs to another agent than the request names. It SHALL answer with the reason and make no task. Requests for a new or the main conversation are not checked. When the store is not where the executor expects it, or a record cannot be read, it SHALL make the task as before.

#### Scenario: Deleted, app-server not restarted since
- **WHEN** a request names a conversation deleted in Lettuce whose files are still on disk
- **THEN** the executor makes no task and answers that the conversation was deleted

#### Scenario: Deleted and removed from disk
- **WHEN** a request names a conversation letta-code no longer holds
- **THEN** the executor makes no task and answers that the conversation does not exist

#### Scenario: Id given to another agent's conversation
- **WHEN** a request names a conversation that belongs to another agent
- **THEN** the executor makes no task and answers that it is another agent's

#### Scenario: Unreadable record
- **WHEN** a conversation's record cannot be read as expected
- **THEN** the executor makes the task
