# outlook/planner-writing Specification

## Purpose

Lets agents create, change, assign and delete Planner tasks as far as the person's level goes, only in the plans and with the people the person listed, checked against each task as it is at that moment, and never repeats a write that may already have happened.

## Requirements

### Requirement: Every write is checked against the task as it is now
Before each write to an existing task the sidecar SHALL read the task from Microsoft, and SHALL check that its plan is listed, whose task it is, and who would be added or taken off. What an agent says about a task's plan or assignees SHALL NOT count.

#### Scenario: A plan that is not listed
- **WHEN** Planner is at `full` and an agent changes a task in a plan the person has not listed
- **THEN** nothing is written, and the answer says that the person can list the plan on the Outlook page

### Requirement: The task is read again right before the write
Right before sending a write to an existing task, a repeated one included, the sidecar SHALL read the task again and check it as it is then. It SHALL NOT change or delete a task that changed since the first read. It SHALL send the ETag Microsoft gave. Microsoft accepts an old one when the newer change was to another field, so someone who joins the task between the last read and the write MAY go unnoticed.

#### Scenario: Someone joins the task meanwhile
- **WHEN** Planner is at `edit`, an agent changes the title of the person's own task, and a colleague is added after the task was first read and before it is read again
- **THEN** nothing is written, and the tool says that the task changed, without trying again

#### Scenario: The same field changed at the last moment
- **WHEN** someone changes a task's title after the last read, and the agent's change of the title then reaches Microsoft
- **THEN** Microsoft refuses it, and the tool says that the task changed, without trying again

### Requirement: Create adds a task for nobody or for the person
At `create` and above, an agent SHALL be able to create a task in a listed plan with a title and, if given, a bucket of that plan, dates, a priority, a description and a checklist. Below `manage` it SHALL be unassigned or assigned to the person only.

#### Scenario: A task for the person
- **WHEN** Planner is at `create` and an agent creates a task assigned to the person in a listed plan
- **THEN** the task is created and the answer gives its id

#### Scenario: A task for a colleague
- **WHEN** Planner is at `edit` and an agent creates a task assigned to `hal@example.com`
- **THEN** nothing is created and the answer says that it needs Planner at `manage`

#### Scenario: The description fails
- **WHEN** the task is created and writing its description then fails
- **THEN** the answer gives the task's id and says that it exists without its description

### Requirement: Edit covers only the person's own tasks
At `edit`, an agent SHALL be able to change the title, bucket, dates, priority, progress, description and checklist of the person's own tasks. It SHALL NOT change any other task, nor change who a task is assigned to.

#### Scenario: Completing an own task
- **WHEN** Planner is at `edit` and an agent marks as complete a task in a listed plan that only the person is assigned to
- **THEN** the task is complete

#### Scenario: A shared task
- **WHEN** Planner is at `edit` and an agent changes a task assigned to the person and a colleague
- **THEN** nothing is written and the answer says that it needs Planner at `manage`

#### Scenario: An unassigned task
- **WHEN** Planner is at `edit` and an agent changes an unassigned task, one it created itself included
- **THEN** nothing is written and the answer says that it needs Planner at `manage`

### Requirement: Manage covers anyone's task and assigns to listed people
At `manage`, an agent SHALL be able to change any task in a listed plan, to add as assignees the person and people the assignee list allows, and to take any assignee off a task. The sidecar SHALL find the person in the directory by the exact address, and SHALL refuse one it doesn't find or finds more than once.

#### Scenario: A listed colleague
- **WHEN** Planner is at `manage`, `@example.com` is on the assignee list, and an agent assigns a task to `hal@example.com`
- **THEN** `hal@example.com` is added and the earlier assignees stay

#### Scenario: One of two is not listed
- **WHEN** an agent assigns a task to one person the list allows and one it doesn't
- **THEN** nobody is added, and the answer names the one that is not on the list

#### Scenario: Handing a task over
- **WHEN** Planner is at `manage` and an agent takes one colleague off a task and adds another whom the list allows
- **THEN** both changes are made in one write

### Requirement: Only full deletes
At `full`, an agent SHALL be able to delete any task in a listed plan. Below `full` the sidecar SHALL delete no task, the person's own included.

#### Scenario: Deleting a shared task
- **WHEN** Planner is at `full` and an agent deletes a task in a listed plan that is assigned to two colleagues
- **THEN** the task is deleted

#### Scenario: The person's own task below full
- **WHEN** Planner is at `manage` and an agent deletes a task that only the person is assigned to
- **THEN** the task stays and the answer says that it needs Planner at `full`

#### Scenario: Taking the others off first
- **WHEN** Planner is at `manage` and an agent takes the other assignees off a shared task and then deletes it
- **THEN** the assignees are taken off, and the task stays

### Requirement: Deleting names one task by its id and its title
The deleting tool SHALL take one task's id and its title, and SHALL delete nothing when the title is not the task's. Its description SHALL say that a deleted task can't be recovered.

#### Scenario: A wrong id
- **WHEN** an agent gives the id of one task and the title of another
- **THEN** neither is deleted and the answer says that they don't match

### Requirement: Only four kinds of write can be sent
The sidecar SHALL send Graph no write but creating a task, changing a task, changing a task's details and deleting a task. It SHALL build the body from fields it knows, and SHALL NOT move a task to another plan.

#### Scenario: A field the tool does not know
- **WHEN** an agent adds a plan's id to the changes of a task
- **THEN** it is refused and nothing is written

### Requirement: A write is not repeated when its outcome is unknown
When a write ends without an answer from Microsoft, the sidecar SHALL NOT send it again, and the tool SHALL say that the outcome is unknown and how to check. Only a write refused because the token expired SHALL be sent once more, after a renewal.

#### Scenario: A create without an answer
- **WHEN** a create is sent and the connection ends before Microsoft answers
- **THEN** no second create is sent, and the answer says to look in the plan before trying again

#### Scenario: An expired token
- **WHEN** Microsoft answers a create with 401
- **THEN** the token is renewed and the create is sent once more, or the answer says that nothing was created
