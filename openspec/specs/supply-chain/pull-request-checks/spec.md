# supply-chain/pull-request-checks Specification

## Purpose

Keeps the checks of a pull request quick enough to wait for, without leaving any of them out, and publishes a build of a branch only when a person asks for one.

## Requirements

### Requirement: A push to a pull request runs the checks once
A push to a branch SHALL run each CI check once, whether or not the branch has an open pull request. Opening a pull request or pushing to it SHALL NOT publish an image.

#### Scenario: A push to an open pull request
- **WHEN** a commit is pushed to a branch of this repository that has an open pull request
- **THEN** every CI check runs once for it, and no image is published

#### Scenario: A pull request from a fork
- **WHEN** somebody opens a pull request from a fork
- **THEN** no publishing workflow starts

### Requirement: A dev build starts by hand
A dev build SHALL start only when a person runs the publishing workflow on a branch other than `main`. It SHALL publish only after every CI check passed for the commit it publishes.

#### Scenario: A person asks for a build
- **WHEN** a person runs the publishing workflow on a branch
- **THEN** all checks run for that commit, then the dev build gets a new tag, and the run says how to install it

#### Scenario: A check fails
- **WHEN** a check fails in that run
- **THEN** nothing is published

#### Scenario: On main
- **WHEN** a person runs the publishing workflow on `main`
- **THEN** the run fails and publishes nothing

### Requirement: A dev build and the branch's checks leave each other alone
The checks that a dev build or a release runs SHALL NOT cancel the checks of a push to the same branch, and SHALL NOT be cancelled by them. A newer push to a branch SHALL still end the checks of the one before.

#### Scenario: A build is started while the checks run
- **WHEN** a person starts a dev build while the checks of the branch's last push run
- **THEN** both runs go on to their end

#### Scenario: A push while a build runs
- **WHEN** a commit is pushed to a branch whose dev build is running its checks
- **THEN** the dev build goes on for the commit it started with

#### Scenario: Two pushes
- **WHEN** a second commit is pushed while the checks of the first run
- **THEN** the checks of the first end, and those of the second run

### Requirement: The parts of the CLI's tests are complete
Where CI spreads the CLI's tests over several jobs, each test SHALL run in exactly one of them. A malformed part, or one that does not exist, SHALL fail and run no test.

#### Scenario: All parts together
- **WHEN** every part that CI names has run
- **THEN** each of the CLI's tests ran once

#### Scenario: A part that does not exist
- **WHEN** the tests are started for part 3 of 2
- **THEN** the run fails with a message and runs no test

#### Scenario: One part fails
- **WHEN** a test fails in one part and the other part passes
- **THEN** `ci-passed` fails
