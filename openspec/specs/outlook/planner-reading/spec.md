# outlook/planner-reading Specification

## Purpose

Lets agents find and read the plans and tasks the person can open in Microsoft Planner, and tells them what they may do with each task, while saying plainly that nothing checks what the text says.

## Requirements

### Requirement: Agents can read every plan the account can open
At `readonly` and above, agents SHALL be able to list the person's plans, a plan's buckets and tasks, and the tasks assigned to the person, and to read one task with its details. Reading SHALL NOT depend on the list of plans agents may write in. The answer that lists plans SHALL say that the list may be incomplete.

#### Scenario: A plan that is not listed for writing
- **WHEN** an agent reads a plan the person can open and has not listed
- **THEN** it gets the plan's tasks

#### Scenario: A plan the account can't open
- **WHEN** an agent asks for a plan that doesn't exist or that Microsoft refuses the account
- **THEN** the tool says that the plan can't be read, and starts no renewal

### Requirement: Reading only reads
The reading client SHALL send only `GET`, to addresses the sidecar builds itself. An id from an agent SHALL be checked for its form before any request. A link to a next page SHALL be used only with the host and path of the request it continues.

#### Scenario: An id that is a path
- **WHEN** an agent gives `../users` as a task's id
- **THEN** it is refused and no request is sent

#### Scenario: A next page at another host
- **WHEN** Graph's link to the next page names another host or another resource
- **THEN** the sidecar refuses it and sends no request there

### Requirement: A task gives what a reader would see
A task SHALL give its title, plan, bucket, progress, priority, dates and its assignees' names, and when read alone also its description, checklist and links. An assignee whose name can't be found SHALL be shown as someone else, never left out. Text SHALL be given as a reader would see it, marked as untrusted.

#### Scenario: Hidden text in a description
- **WHEN** a task's description holds invisible characters or markup
- **THEN** the agent gets only the visible text, with the note that it is untrusted

#### Scenario: A name that can't be found
- **WHEN** a task has two assignees and the directory gives a name for one
- **THEN** the answer shows that name and one other person

### Requirement: An answer says what the agent may do with a task
A task SHALL say whether it is the person's own and whether its plan is listed for writing. A task SHALL be the person's own only when the connected account is its only assignee.

#### Scenario: A shared task
- **WHEN** a task is assigned to the person and to `hal@example.com`
- **THEN** the answer says that it is not the person's own

#### Scenario: An unassigned task the person created
- **WHEN** a task was created by the person and has no assignee
- **THEN** the answer says that it is not the person's own

#### Scenario: A task a colleague gave the person
- **WHEN** a task was created by `hal@example.com` and only the person is assigned
- **THEN** the answer says that it is the person's own

### Requirement: Long lists come in pages
A list SHALL be short enough that Lettuce passes it on whole, and SHALL give a cursor when there is more. A cursor SHALL work only for the same request and connection, and SHALL end when Planner is turned off.

#### Scenario: A plan with hundreds of tasks
- **WHEN** an agent follows the cursors through a plan that doesn't change meanwhile
- **THEN** it gets each task once

### Requirement: Planner text is not screened, and the answer says so
The sidecar SHALL NOT send Planner text to the mail screen. While screening is on, each answer with Planner text SHALL carry `screen: unscreened`, and SHALL NOT count in the page's number of unscreened mail.

#### Scenario: Screening is on
- **WHEN** screening is on and an agent reads a task
- **THEN** the screen gets no request and the answer says `screen: unscreened`
