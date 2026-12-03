# code-server/source-control Specification

## Purpose
States what the code editor's Source Control may run when it calls git in the shell container on a workspace that agents can write, so opening a folder never runs commands an agent planted in a repository's config.

## Requirements

### Requirement: A repository's own config runs no command in Source Control
Every git command Source Control runs SHALL override each setting from the repository's own config (local and worktree scope, and files it includes) that would run a command: the fsmonitor, the hooks path, the ssh command, the pager, ask-pass, credential helpers, signing programs, the `ext::` transport, filter, diff, text conversion and merge drivers, and the external diff. Listing that config SHALL run nothing.

#### Scenario: A planted fsmonitor
- **WHEN** an agent sets `core.fsmonitor` in a workspace repository to a script, and the person opens that folder in the editor
- **THEN** Source Control shows the repository's status and the script never runs

#### Scenario: A planted hook
- **WHEN** a workspace repository has a `pre-commit` hook, and the person commits from Source Control
- **THEN** the commit is made and the hook does not run

#### Scenario: A planted filter
- **WHEN** a repository's own config defines `filter.x.clean` as a command and its `.gitattributes` applies `filter=x`
- **THEN** Source Control's status and diff run no command, and show the file's content unfiltered

#### Scenario: A setting from an included file
- **WHEN** a repository's config includes another file that sets `core.sshCommand`
- **THEN** that setting is overridden as if it were in the repository's config

### Requirement: The shell image's own git settings stay
Settings from the shell image's global and system config SHALL apply to Source Control as before.

#### Scenario: Git LFS installed in the image
- **WHEN** the shell image's global config defines the `lfs` filter and a repository uses it
- **THEN** Source Control uses that filter as before

### Requirement: A repository that points outside the workspaces is refused
Source Control's git SHALL refuse a repository whose `.git` is a file or link that points outside `/work`, and say so.

#### Scenario: A gitdir elsewhere
- **WHEN** a workspace folder's `.git` file says `gitdir: /root/.ssh-repo`
- **THEN** Source Control's git command fails with a message that the repository points outside the workspaces, and runs nothing from it

### Requirement: The terminal is unchanged
git run in the editor's terminal SHALL behave as git does in any shell, the repository's config included. The code editor guide SHALL say so, and that Source Control does not run a repository's hooks.

#### Scenario: Committing in the terminal
- **WHEN** the person commits in the terminal in a repository with a `pre-commit` hook
- **THEN** the hook runs, as in any shell

### Requirement: The guide says what the shell is
The code editor guide SHALL say that the shell container reaches the internet and the host's network directly, outside pipelock and its receipts, and that code an agent wrote can read what is typed in the terminal, so credentials belong in `lolloctl toolbox`.

#### Scenario: A person about to log in from the terminal
- **WHEN** a person reads the code editor guide's security model
- **THEN** it tells them not to type credentials in the editor's terminal and to use `lolloctl toolbox` for credentialed work
