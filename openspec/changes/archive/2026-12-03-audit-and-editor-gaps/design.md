# Design

## Context

See `proposal.md` for the motivation and `SECURITY_AUDIT.md` (SEC-102, SEC-103, SEC-109, SEC-111, SEC-116, SEC-117) for the evidence. What shapes the approach:

- **Skills install.** `SKILLS_INSTALL` runs in the app-server through `compose exec`, extracts a tar into `mktemp -d "$d/.lolloctl.XXXXXX"` inside the skills folder, then moves each skill into place; its comment says "skill discovery ignores dot directories", which the audit found false for letta-code (`src/agent/skills.ts` reads any `SKILL.md` at any depth).
- **Audit.** `AUDIT_SCAN` runs in a backup-image container with `letta-home` read-only at `/src`; it emits `more DIR N` when a listing is capped (`top skills 500`, `files ... 200`). `audit_collect` turns `more` into a note and skips `skills/.lolloctl.*` (`lolloctl:2483`). `audit_find` is the one way to make an acceptable finding.
- **Rules that bind:** `audit` reads state only from the backup-image container and the container's changes only from `docker diff`, never through `compose exec`; it only reports (`lib/README.md`). Text from containers goes through `printable`, or `inert_stderr` for a non-interactive `compose exec`. `compose exec` for files and read-only CLI calls is the limit of how lolloctl touches a stack's services.
- **Source Control.** `git.path` is the fixed `shell-git`, which runs `cd DIR && exec agent-env env ... git ARGS` over one SSH connection into `lollo-code-server-exec`. The toolbox already forces git settings in command scope (`TOOLBOX_GIT_CONFIG`, passed as `GIT_CONFIG_COUNT/KEY/VALUE`). `scripts/code-server-e2e.sh` asserts today that a planted `core.fsmonitor` and a pre-commit hook run in the shell from Source Control.
- **BFF.** Upstream's BFF runs in the app-server's network namespace (`network_mode: service:app-server`) but its own process namespace; the tunnel sends Lettuce's requests to `http://app-server:8080` (`lib/cloudflare.sh`). `refresh_mcp_skill` restarts the BFF alone.
- **`printable`.** `PRINTABLE_JQ` escapes C0, DEL, C1 and U+202A–U+202E, U+2066–U+2069, with jq working on code points.

## Goals / Non-Goals

**Goals:**

- The audit never says "nothing to report" over something it did not read, inside the scope it has.
- Opening a workspace folder in the editor runs nothing an agent wrote.
- What the guides say about the audit, the shell, Google mail and Gotenberg is true.

**Non-Goals:**

- Reading more places (mods, memory git config, hooks, crons, permission modes): the content classifier, a later change.
- Recording the shell's traffic or taking its direct route away.
- Moving the BFF out of the agents' namespace (upstream), or shortening its session.

## Decisions

### 1. The installer's temporary folder lives beside `skills/`, not in it

`SKILLS_INSTALL` makes its folder with `mktemp -d "$d/../lollo/.skills-tmp.XXXXXX"`, in lollo's own namespace beside the executor, not in what Lettuce manages (same volume, so `mv` stays a rename; leftovers of a run cut short are removed on the next, and an empty `lollo/` it made is removed again; changed in review from `$d/../.lolloctl-skills-tmp.XXXXXX`) and removes `"$d"/.lolloctl.*` before installing. The audit then drops `.lolloctl.*` from its skip list; `.lolloctl-skills` (the manifest file) stays exempt, as its content is already compared.

*Why not keep the skip and limit it to the live folder (the audit's proposal):* the audit cannot tell a live folder from a planted one, and the folder is a load point while it exists. Outside `skills/` it is neither.

### 2. `more` becomes a finding, not acceptable

`audit_collect` adds `"<dir>: N more entries were not read; the audit cannot say they are clean"` to `A_FINDINGS` directly (not through `audit_find`), since a count is no content to accept. Raising the caps is not part of this change.

### 3. `shell-git` neutralises the repository's config in the same SSH call

The remote command `shell-git` builds becomes a fixed Bash snippet, then the quoted folder and arguments:

1. In a repository (`git rev-parse --git-dir` succeeds), refuse when the resolved git directory or common directory is outside `/work`.
2. List the repository's own config without running anything: `git config --list --local --includes --name-only -z`, and the same with `--worktree` when worktree config is on.
3. For each key matching a fixed set of patterns (`core.fsmonitor`, `core.hookspath`, `core.sshcommand`, `core.pager`, `core.askpass`, `core.gitproxy`, `credential.*helper`, `gpg.program`, `gpg.*.program`, `protocol.ext.allow`, `diff.external`, `filter.*.*`, `diff.*.textconv`, `diff.*.command`, `merge.*.driver`, `sequence.editor`), add a command-scope override with a value git treats as "no command"; command scope beats the repository's config. Overrides are passed as `GIT_CONFIG_COUNT/KEY/VALUE`, as the toolbox does, and the fixed ones (`core.fsmonitor=false`, `core.hooksPath` to an empty directory, `protocol.ext.allow=never`) are always passed.
4. `exec agent-env env ... git ARGS`, as today.

The neutral value per key is fixed by a test with real git in the shell image (for example, an empty `filter.<name>.process` with `filter.<name>.required=false` disables a filter). Where git has no neutral value for a key, the snippet refuses the command with a message naming the key and pointing at the terminal, rather than running it.

Only the repository's own scopes are listed, so the image's global and system config (Git LFS's filter, for instance) are untouched.

*Why one SSH call:* Source Control runs many git calls; a second round trip per call would slow every status refresh.

*Why not a helper script in the shell image:* the shell runs as root with whatever the person runs in its terminal, so a file there can be replaced until the container is recreated; the snippet comes from the editor's read-only image on every call.

*Alternative considered:* a fixed override list only, like the toolbox's. Rejected: filters and drivers have repository-chosen names, so a fixed list misses them.

### 4. Who holds Lettuce's port: a read-only look from the BFF's container

`bff_listener NAME` runs `compose NAME exec -T bff` with a fixed read-only command (cat `/proc/net/tcp` and `/proc/net/tcp6`, then list the BFF's own processes' socket inodes from `/proc/[0-9]*/fd`), stderr through `inert_stderr`. lolloctl parses the output itself: the inode of the listener on port 8080 (one readonly constant, shared with the tunnel's ingress in `lib/cloudflare.sh`) must be among the BFF's socket inodes. The BFF's process namespace is its own, so an agent process cannot appear in that list; the network tables are the kernel's.

`cmd_status` calls it per running stack; `refresh_mcp_skill` calls it after the restart, retrying for up to 30 seconds while the BFF starts. A mismatch is a `warn`; a failed read is an `info` line. Neither changes an exit status.

*Why `compose exec` and not the audit's container:* this is a read-only command in an upstream service, which the CLI rules allow, and the audit's container cannot see processes. Joining the app-server's namespaces from a helper container would be a new way into the agents' container.

*Open point settled at implementation:* if the BFF image lacks a needed tool (it is a Node image), the command uses only shell built-ins and `/proc`.

### 5. `printable` escapes Unicode format characters

`PRINTABLE_JQ` adds the format characters to its escaped set, enumerated as ranges (jq has no category test): U+00AD, U+0600–U+0605, U+061C, U+06DD, U+070F, U+0890–U+0891, U+08E2, U+180E, U+200B–U+200F, U+202A–U+202E, U+2060–U+2064, U+2066–U+206F, U+FEFF, U+FFF9–U+FFFB, U+110BD, U+110CD, U+13430–U+1343F, U+1BCA0–U+1BCA3, U+1D173–U+1D17A, U+E0001, U+E0020–U+E007F. A test compares the list with Python's `unicodedata` where Python is available.

*Why escape rather than drop:* this is the operator's view of what is there; dropping would hide it.

### 6. Docs

- `docs/incident-response.md`: in step 1, a "What the audit does not read" list (the places in the audit's SEC-102 table) and the receipts sentence corrected for the code editor's shell and `google-mcp`; in step 3, that memory can hold code (mods, its git config), so a restore or "read the memory" must include those, and a restore brings back memory and workspaces as they were; in step 4, review the Google account's third-party access.
- `docs/code-server.md`: the shell is a second way out, not recorded, reaching the host's network; what is typed in the terminal is readable by agent code there; Source Control runs no repository hooks or drivers; credentialed work in `lolloctl toolbox`.
- `docs/egress-firewall.md`: mail and attachment fetches through Google Workspace go out through `google-mcp`'s own route, unrecorded.
- `docs/doc-tools.md`: the vault is not on the document network; what is there is each stack's app-server namespace, including servers agents start without authentication; Gotenberg sees every stack's documents in transit.

## Risks / Trade-offs

- [A neutral value that is not neutral in some git version] → each key has a test with the git in the shell image; a refusal is the fallback, never running the command.
- [Source Control commits skip the repository's hooks] → stated in the guide; the terminal runs them.
- [A finding on existing stacks for a leftover `.lolloctl.*`] → `lolloctl skills` removes it; a release upgrade runs it for every stack.
- [The port check is fooled by a process inside the BFF's container] → only the BFF's image runs there; agents cannot start a process in it.
- [Escapes in names that use joiners] → operator views only; models and pages are not affected.

## Migration Plan

Nothing stored changes. The first `lolloctl skills` after the upgrade removes old temporary folders. Rollback: the previous version skips `.lolloctl.*` again and writes its temporary folder inside `skills/`.
