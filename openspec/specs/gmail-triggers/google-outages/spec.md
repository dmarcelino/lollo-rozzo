# gmail-triggers/google-outages Specification

## Purpose
Governs what Gmail triggers do when Gmail cannot be read for a while: when the person is told, and which of the mail that arrived meanwhile is checked once Gmail can be read again.

## Requirements

### Requirement: The person is told when Gmail stops being checked
When Gmail has been unreadable for 15 minutes for a reason someone must fix, and a trigger or mail screening is on, the service SHALL send the person one notice through the notifications service. Those reasons are an expired or revoked sign-in, Google disconnected or switched off, and Gmail not allowed. The time counts from the first check that finds the problem.

#### Scenario: Sign-in expired
- **WHEN** Google refuses the saved sign-in and still does 15 minutes later
- **THEN** the person's devices show one "Gmail triggers: " notice, at the first check after those 15 minutes

#### Scenario: Google disconnected
- **WHEN** the person disconnects Google in Lettuce while a trigger is on, and 15 minutes pass
- **THEN** the notice is sent while mail that arrived meanwhile can still be caught up by reconnecting

#### Scenario: Fixed in time
- **WHEN** Gmail is unreadable for 10 minutes and then works again
- **THEN** no notice is sent

#### Scenario: Nothing uses Gmail
- **WHEN** Gmail becomes unreadable while every trigger and mail screening are off
- **THEN** no notice is sent

#### Scenario: Only screening is on
- **WHEN** every trigger is off, mail screening is on, and Gmail is unreadable for 15 minutes
- **THEN** the notice is sent

#### Scenario: Gmail was never connected
- **WHEN** a stack has never read Gmail successfully and Google is not connected
- **THEN** no notice is sent

### Requirement: Passing errors send no alert
The service SHALL NOT send this notice for a network error, a Gmail rate limit or an error answer from Google that does not mean the sign-in or permission is gone.

#### Scenario: Google unreachable
- **WHEN** Gmail cannot be reached for an hour and the sign-in is still valid
- **THEN** no notice is sent, and mail that arrived meanwhile is checked once Gmail answers

### Requirement: One alert per outage
The service SHALL send at most one accepted notice per outage, also across a restart and when the reason changes. An outage ends when Gmail is read successfully. A notice the notifications service did not accept SHALL be tried again at the next check while the outage lasts.

#### Scenario: Long outage
- **WHEN** the sign-in stays expired for a week and the stack restarts twice
- **THEN** the person gets one notice

#### Scenario: Notifications service down
- **WHEN** the notice is due while the notifications service is unreachable, and Gmail is still unreadable when it is back
- **THEN** the notice is sent once the service accepts it

#### Scenario: A second outage
- **WHEN** Gmail works again after an outage that sent a notice, and later becomes unreadable for 15 minutes
- **THEN** a new notice is sent

### Requirement: The alert says what happened and what to do
The notice SHALL say why Gmail is not checked, when it was last checked, that it is fixed in Lettuce's Settings -> Google, and which mail is still checked after reconnecting. It SHALL link to the Triggers page. It SHALL NOT contain an email address, a trigger's name or anything from an email.

#### Scenario: Expired sign-in
- **WHEN** the notice is sent for an expired sign-in
- **THEN** it says that after reconnecting, mail from the last 48 hours is checked

#### Scenario: Disconnected or switched off
- **WHEN** the notice is sent because Google is disconnected or switched off
- **THEN** it says that mail arriving meanwhile is skipped once this has lasted 30 minutes

### Requirement: A long sign-in outage is caught up for its last 48 hours
When an expired sign-in is fixed more than 48 hours after the last successful check, the service SHALL check the mail that arrived in the 48 hours before the first successful check, and SHALL NOT start a run for mail older than that.

#### Scenario: Back after 20 days
- **WHEN** the sign-in was expired for 20 days, mail matching a trigger arrived 10 days ago and 3 hours ago, and the person reconnects
- **THEN** the mail from 3 hours ago starts a run and the mail from 10 days ago does not

#### Scenario: Back within 48 hours
- **WHEN** the sign-in was expired for 12 hours and the person reconnects
- **THEN** all mail that arrived meanwhile is checked and no notice about unchecked mail is shown

#### Scenario: Gmail fails during the catch-up
- **WHEN** Gmail stops answering partway through the catch-up
- **THEN** no run is started from it, and the whole catch-up is tried again at the next check

### Requirement: An outage whose Gmail history expired is caught up
When an expired sign-in is fixed within 48 hours but Gmail no longer has its change history since the last successful check, the service SHALL check the mail that arrived since that check.

#### Scenario: History gone after a day
- **WHEN** the sign-in was expired for 24 hours and Gmail no longer has the history since the last check
- **THEN** matching mail from those 24 hours starts runs, and no notice about unchecked mail is shown

### Requirement: Google switched off on purpose is not caught up
When Google was switched off, disconnected or not allowed to read Gmail for more than 30 minutes in a row, the service SHALL start again from now and check none of the mail that arrived meanwhile, however long the outage lasted.

#### Scenario: Switched off for an hour
- **WHEN** the person switches Google off for an hour and matching mail arrives meanwhile
- **THEN** that mail starts no run, and the page says between which times mail was not checked

### Requirement: Caught-up mail meets the same rules and limits
Caught-up mail SHALL meet every check that newly arrived mail meets: the trigger's labels and senders, Gmail's sender verification, the cap on new senders, the hourly limit and the limits on mail per check. No email SHALL be handled twice. Its labels are those it has at the time of the catch-up.

#### Scenario: Sender not verified
- **WHEN** a caught-up email claims a listed sender, Gmail did not verify it, and the trigger requires that
- **THEN** it starts no run

#### Scenario: Many emails
- **WHEN** 80 caught-up emails match a trigger limited to one run per hour
- **THEN** one run starts with the 30 oldest and the rest wait for the next allowed runs

#### Scenario: Handled before the outage
- **WHEN** an email was handled just before the sign-in expired and the catch-up finds it again
- **THEN** it starts no second run

#### Scenario: Archived meanwhile
- **WHEN** the person archived an email during the outage and the trigger watches only the inbox
- **THEN** that email starts no run

### Requirement: Caught-up inbox mail is screened first
With mail screening on, the service SHALL screen every caught-up email that is in the inbox, whether or not a trigger matches it, under the same limits and with the same outcomes as newly arrived inbox mail. A caught-up inbox email SHALL start no run while it waits for its verdict.

#### Scenario: Found under another label
- **WHEN** screening is on and a caught-up email is in the inbox and under the label "Invoices", which is the only label a trigger watches
- **THEN** it is screened, and the trigger's run waits for the verdict

#### Scenario: Suspect mail from the outage
- **WHEN** a caught-up email from an untrusted sender gets a `suspect` verdict and matches a trigger
- **THEN** no run starts and the page lists it under held mail

#### Scenario: More than one check can screen
- **WHEN** more inbox mail is caught up than one check may screen
- **THEN** the rest is screened in the following checks, oldest first, and its runs wait until then, at most for the hour that new mail waits

### Requirement: The page names only the mail that was skipped
After a catch-up of a sign-in outage longer than 48 hours, the Triggers page SHALL say between which times mail was not checked, ending where the caught-up 48 hours begin, and that newer mail was checked. The notice SHALL stay for 7 days unless dismissed.

#### Scenario: Notice after 20 days
- **WHEN** the last successful check was on 1 March at 10:00 and the person reconnects on 21 March at 08:00
- **THEN** the page says mail between 1 March 10:00 and 19 March 08:00 was not checked and that newer mail was
