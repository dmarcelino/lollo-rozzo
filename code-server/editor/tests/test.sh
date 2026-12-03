#!/bin/bash
# Tests of the editor image, run in its `test` stage (tests/run-sidecar.sh
# code-server), as root and without the network. Each test_* function runs in a
# subshell; ssh is a fake that records what the terminal sends, and the real
# code-server binary is swapped for a fake before the entrypoint tests.
set -uo pipefail

EXT=/opt/code-server/lib/vscode/extensions
HERE=/opt/lollo-editor
FAKES=$(mktemp -d)
passed=0 failed=0

fail() {
  echo "    $*" >&2
  exit 1
}
eq() { [[ $1 == "$2" ]] || fail "expected [$2], got [$1]"; }

# A fake ssh: records its arguments, one per line, and the remote command alone.
cat >"$FAKES/ssh" <<'EOF'
#!/bin/bash
printf '%s\n' "$@" >"$FAKE_LOG"
printf '%s' "${!#}" >"$FAKE_LOG.command"
EOF
chmod +x "$FAKES/ssh"
# What the remote shell sees: agent-env that runs its command, and an env that
# prints where it runs and its arguments, one per line.
mkdir -p "$FAKES/remote"
cat >"$FAKES/remote/agent-env" <<'EOF'
#!/bin/bash
exec "$@"
EOF
cat >"$FAKES/remote/env" <<'EOF'
#!/bin/bash
printf 'pwd=%s\n' "$PWD"
printf '[%s]\n' "$@"
EOF
chmod +x "$FAKES/remote/agent-env" "$FAKES/remote/env"

# remote: runs the recorded command the way sshd does (bash -c), with the fakes on
# PATH and the shell's real git (Debian's, kept off the image's PATH) behind them
remote() { PATH=$FAKES/remote:/usr/lib/git-core:$PATH TERM=xterm-256color bash -c "$(cat "$FAKE_LOG.command")"; }

test_only_the_listed_extensions_are_kept() {
  local d pattern keep
  for d in "$EXT"/*/; do
    d=$(basename "$d")
    keep=
    while read -r pattern; do
      case $pattern in '' | '#'*) continue ;; esac
      # shellcheck disable=SC2254 # the patterns are globs (theme-*)
      case $d in $pattern) keep=1 ;; esac
    done <"$HERE/extensions-kept"
    [[ -n $keep ]] || fail "$d is not in extensions-kept"
  done
  for d in ms-vscode.js-debug npm gulp markdown-math ipynb simple-browser copilot terminal-suggest; do
    [[ ! -e $EXT/$d ]] || fail "$d is still there"
  done
  # A listed name that a release renamed would silently drop a feature.
  while read -r pattern; do
    case $pattern in '' | '#'* | *'*'*) continue ;; esac
    [[ -d $EXT/$pattern ]] || fail "$pattern is listed but not in the release"
  done <"$HERE/extensions-kept"
  [[ -f $EXT/node_modules/typescript/lib/tsserver.js ]] || fail "the bundled TypeScript is missing"
}

test_the_markdown_preview_stays_strict_and_has_no_markdown_editor() {
  local md=$EXT/markdown-language-features
  grep -qE 'getSecurityLevelForResource\([A-Za-z_$][A-Za-z0-9_$]*\)\{return 0;' "$md/dist/extension.js" ||
    fail "the preview's security level is not pinned to Strict"
  eq "$(jq -r '[.contributes.customEditors[].viewType] | join(" ")' "$md/package.json")" vscode.markdown.preview.editor
  [[ ! -e $md/markdown-editor-out ]] || fail "the Markdown Editor's bundle is still there"
  jq -e '.contributes.commands | map(.command) | index("markdown.showPreviewToSide")' "$md/package.json" >/dev/null ||
    fail "no preview command"
}

test_git_opens_repositories_without_a_trust_prompt() {
  local js=$EXT/git/dist/main.js
  eq "$(grep -o '(async()=>!0)(' "$js" | wc -l)" 2
  ! grep -qE 'requestResourceTrust|isResourceTrusted' "$js" || fail "a trust call is left"
}

test_nothing_to_run_workspace_code_with() {
  local c
  # git above all: if shell-git ever failed, the git extension would look for one.
  for c in git node nodejs npm npx python3 python gcc cc make; do
    ! command -v "$c" >/dev/null || fail "$c is on PATH"
  done
  [[ ! -s /etc/shells ]] || fail "/etc/shells lists shells VS Code would offer as profiles"
}

# CODE_SERVER_VERSION is the Dockerfile's pin, set in the `test` stage.
test_code_server_runs_from_the_image() {
  /opt/code-server/bin/code-server --version | grep -q "^${CODE_SERVER_VERSION//./\\.} " ||
    fail "not version $CODE_SERVER_VERSION"
}

# The real code-server, before the fake replaces it: with --config it reads only the
# image's file and writes none of its own on /data, where a file could set what
# lolloctl check refuses on the command line.
test_code_server_reads_only_the_images_config() {
  local home pid started=
  home=$(mktemp -d)
  HOME=$home XDG_CONFIG_HOME=$home/.config /opt/code-server/bin/code-server --config "$HERE/config.yaml" \
    --socket "$home/editor.sock" --auth none --disable-telemetry --disable-update-check >/dev/null 2>&1 &
  pid=$!
  for _ in $(seq 60); do
    [[ -S $home/editor.sock ]] && started=1 && break
    sleep 0.5
  done
  kill "$pid" 2>/dev/null
  wait "$pid" 2>/dev/null || true
  [[ -n $started ]] || fail "code-server did not start with the image's config"
  [[ ! -e $home/.config/code-server ]] || fail "code-server wrote a config of its own"
}

test_the_terminal_prints_the_notice_and_opens_bash_through_agent_env() {
  local out
  mkdir -p /work/agent-2
  cd /work/agent-2 || exit 1
  out=$(FAKE_LOG=$FAKES/term.log PATH=$FAKES:$PATH "$HERE/bin/exec-shell")
  grep -q "never store tokens or passwords here" <<<"$out" || fail "no notice"
  eq "$(sed -n '1,4p' "$FAKES/term.log" | tr '\n' ' ')" "-F /opt/lollo-editor/ssh_config -tt lollo-code-server-exec "
  out=$(cd / && FAKE_LOG=$FAKES/term.log remote)
  eq "$out" "pwd=/work/agent-2
[TERM=xterm-256color]
[bash]
[-i]"
}

test_the_terminal_opens_in_any_directory_name() {
  local dir="/work/agent 3/it's \$HOME \"x\"" out
  mkdir -p "$dir"
  cd "$dir" || exit 1
  FAKE_LOG=$FAKES/term3.log PATH=$FAKES:$PATH "$HERE/bin/exec-shell" >/dev/null
  out=$(cd / && FAKE_LOG=$FAKES/term3.log remote)
  eq "$(head -1 <<<"$out")" "pwd=$dir"
}

test_the_terminal_opens_in_work_from_a_folder_the_shell_lacks() {
  local d out
  mkdir -p /work /data/home /tmp/workspace
  for d in /data/home /tmp/workspace /; do
    cd "$d" || exit 1
    out=$(FAKE_LOG=$FAKES/term4.log PATH=$FAKES:$PATH "$HERE/bin/exec-shell")
    grep -q "starting in /work" <<<"$out" || fail "$d: no word that the terminal starts in /work"
    out=$(cd / && FAKE_LOG=$FAKES/term4.log remote)
    eq "$(head -1 <<<"$out")" "pwd=/work"
  done
  cd /work || exit 1
  out=$(FAKE_LOG=$FAKES/term4.log PATH=$FAKES:$PATH "$HERE/bin/exec-shell")
  ! grep -q "starting in" <<<"$out" || fail "/work itself is not a folder the shell lacks"
}

test_the_terminal_passes_the_exit_status() {
  mkdir -p "$FAKES/seven"
  printf '#!/bin/bash\nexit 7\n' >"$FAKES/seven/ssh"
  chmod +x "$FAKES/seven/ssh"
  local rc=0
  PATH=$FAKES/seven:$PATH "$HERE/bin/exec-shell" >/dev/null || rc=$?
  eq "$rc" 7
}

# The overrides every Source Control call gets, outside a repository too.
GIT_FIXED="[GIT_CONFIG_COUNT=7]
[GIT_CONFIG_KEY_0=core.fsmonitor]
[GIT_CONFIG_VALUE_0=false]
[GIT_CONFIG_KEY_1=core.hooksPath]
[GIT_CONFIG_VALUE_1=/dev/null]
[GIT_CONFIG_KEY_2=protocol.ext.allow]
[GIT_CONFIG_VALUE_2=never]
[GIT_CONFIG_KEY_3=gpg.program]
[GIT_CONFIG_VALUE_3=/usr/bin/gpg]
[GIT_CONFIG_KEY_4=gpg.openpgp.program]
[GIT_CONFIG_VALUE_4=/usr/bin/gpg]
[GIT_CONFIG_KEY_5=gpg.x509.program]
[GIT_CONFIG_VALUE_5=/usr/bin/gpgsm]
[GIT_CONFIG_KEY_6=gpg.ssh.program]
[GIT_CONFIG_VALUE_6=/usr/bin/ssh-keygen]"
GIT_ENV="[LC_ALL=C.UTF-8]
[LANGUAGE=en]
[GIT_TERMINAL_PROMPT=0]
[GIT_EDITOR=true]
$GIT_FIXED
[git]"

test_git_runs_in_the_shell_with_every_argument_intact() {
  local dir="/work/agent 3/it's \$HOME \"x\"" out
  mkdir -p "$dir"
  cd "$dir" || exit 1
  FAKE_LOG=$FAKES/git.log PATH=$FAKES:$PATH "$HERE/bin/shell-git" -c a=b status -- 'f;rm -rf /' "\$(x)" '' 'a
b'
  eq "$(sed -n '1,4p' "$FAKES/git.log" | tr '\n' ' ')" "-F /opt/lollo-editor/ssh_config -T lollo-code-server-exec "
  out=$(cd / && FAKE_LOG=$FAKES/git.log remote)
  eq "$out" "pwd=$dir
$GIT_ENV
[-c]
[a=b]
[status]
[--]
[f;rm -rf /]
[\$(x)]
[]
[a
b]"
}

test_git_passes_stdin_and_the_exit_status() {
  mkdir -p /work/agent-4 "$FAKES/pipe" "$FAKES/pipe-remote"
  # An ssh that runs the remote command at once, and a git that echoes its stdin.
  # shellcheck disable=SC2016 # expanded by the fake
  printf '#!/bin/bash\nPATH=%q:$PATH exec bash -c "${!#}"\n' "$FAKES/pipe-remote" >"$FAKES/pipe/ssh"
  printf '#!/bin/bash\nexec "$@"\n' >"$FAKES/pipe-remote/agent-env"
  printf '#!/bin/bash\ncat\nexit 3\n' >"$FAKES/pipe-remote/git"
  chmod +x "$FAKES/pipe/ssh" "$FAKES/pipe-remote/agent-env" "$FAKES/pipe-remote/git"
  cd /work/agent-4 || exit 1
  local out rc=0
  out=$(printf 'the message\n' | PATH=$FAKES/pipe:$PATH "$HERE/bin/shell-git" commit --file -) || rc=$?
  eq "$out" "the message"
  eq "$rc" 3
}

# The git extension runs git with LC_ALL=en_US.UTF-8, which the image lacks: no
# warning about it may reach git's stderr, which the extension reads.
test_git_writes_nothing_of_its_own_to_stderr() {
  local err
  mkdir -p /work/agent-5
  cd /work/agent-5 || exit 1
  err=$(LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8 FAKE_LOG=$FAKES/git5.log PATH=$FAKES:$PATH \
    "$HERE/bin/shell-git" status 2>&1 >/dev/null)
  eq "$err" ""
}

# The extension runs git status with GIT_OPTIONAL_LOCKS=0, so it never takes
# index.lock in a repository agents are writing to; SSH sends no environment.
test_git_keeps_the_extensions_optional_locks_setting() {
  local out
  mkdir -p /work/agent-6
  cd /work/agent-6 || exit 1
  GIT_OPTIONAL_LOCKS=0 FAKE_LOG=$FAKES/git6.log PATH=$FAKES:$PATH "$HERE/bin/shell-git" status
  out=$(cd / && FAKE_LOG=$FAKES/git6.log remote)
  eq "$out" "pwd=/work/agent-6
[LC_ALL=C.UTF-8]
[LANGUAGE=en]
[GIT_TERMINAL_PROMPT=0]
[GIT_EDITOR=true]
[GIT_OPTIONAL_LOCKS=0]
$GIT_FIXED
[git]
[status]"
}

# The extension runs some calls from its home folder (the merge editor's
# merge-file, safe.directory), and asks for the version from wherever it runs:
# outside /work they run in /, which is no repository in the shell.
test_git_runs_calls_from_folders_the_shell_lacks_in_root() {
  local out
  mkdir -p /data/home
  cd /data/home || exit 1
  FAKE_LOG=$FAKES/nowhere.log PATH=$FAKES:$PATH "$HERE/bin/shell-git" config --global --add safe.directory /work/x
  out=$(cd / && FAKE_LOG=$FAKES/nowhere.log remote)
  eq "$out" "pwd=/
$GIT_ENV
[config]
[--global]
[--add]
[safe.directory]
[/work/x]"
  FAKE_LOG=$FAKES/nowhere.log PATH=$FAKES:$PATH "$HERE/bin/shell-git" --version
  out=$(cd / && FAKE_LOG=$FAKES/nowhere.log remote)
  eq "$out" "pwd=/
$GIT_ENV
[--version]"
}

# Source Control against real git: an ssh that runs the remote command at once,
# with the shell's git (Debian's, as in lollo-code-server-exec) on PATH. Each test
# gets its own global config (GIT_CONFIG_GLOBAL, which reaches git through the
# fakes as through nothing else) and its own /tmp/ran, where every command a
# repository plants leaves a mark.
mkdir -p "$FAKES/real" "$FAKES/real-remote"
# shellcheck disable=SC2016 # expanded by the fake
printf '#!/bin/bash\n[[ " $* " != *" -O "* ]] || exit 0\nPATH=%q:/usr/lib/git-core:$PATH exec bash -c "${!#}"\n' \
  "$FAKES/real-remote" >"$FAKES/real/ssh"
printf '#!/bin/bash\nexec "$@"\n' >"$FAKES/real-remote/agent-env"
chmod +x "$FAKES/real/ssh" "$FAKES/real-remote/agent-env"

# g ARGS... -> git as the person runs it in the terminal (or as an agent does)
g() { /usr/lib/git-core/git "$@"; }
# sc ARGS... -> git as Source Control runs it, from the current folder
sc() { PATH=$FAKES/real:$PATH "$HERE/bin/shell-git" "$@"; }
# plant NAME -> a command that leaves the mark /tmp/ran/NAME and passes stdin on
plant() { printf 'touch /tmp/ran/%s; cat' "$1"; }
# repo DIR -> a repository with one commit, an identity, and a fresh global config
repo() {
  GIT_CONFIG_GLOBAL=$(mktemp)
  export GIT_CONFIG_GLOBAL
  rm -rf /tmp/ran "$1"
  mkdir -p /tmp/ran "$1"
  cd "$1" || exit 1
  g init -q -b main .
  g config user.name alfred
  g config user.email alfred@example.com
  echo one >f.txt
  g add f.txt
  g commit -q -m one
}
nothing_ran() {
  local ran
  ran=$(ls /tmp/ran)
  [[ -z $ran ]] || fail "planted commands ran: $ran"
}

test_source_control_runs_no_command_a_repository_sets() {
  repo /work/sc-1
  g init -q --bare /work/sc-1-up.git
  g push -q /work/sc-1-up.git main
  mkdir hooks
  for h in pre-commit commit-msg post-commit; do
    printf '#!/bin/sh\ntouch /tmp/ran/%s\n' "$h" | tee "hooks/$h" >".git/hooks/$h"
    chmod +x "hooks/$h" ".git/hooks/$h"
  done
  printf '*.txt filter=x diff=x merge=x\n' >.gitattributes
  g -c filter.x.clean=cat add .gitattributes
  g commit -q -m attributes
  mkdir -p .git/objects/info
  echo /work/sc-1-up.git/objects >.git/objects/info/alternates
  g remote add up /work/sc-1-up.git
  g remote add proxied git://127.0.0.1/x
  g remote add helper evil::x
  local k
  while read -r k; do
    g config "$k" "$(plant "$k")"
  done <<'KEYS'
core.fsmonitor
core.hooksPath
core.sshCommand
core.pager
pager.status
core.askPass
core.alternateRefsCommand
core.gitProxy
credential.helper
credential.https://example.com.helper
gpg.program
gpg.ssh.program
gpg.ssh.defaultKeyCommand
sequence.editor
filter.x.clean
filter.x.smudge
filter.x.process
diff.x.textconv
merge.x.driver
remote.up.uploadpack
remote.up.receivepack
KEYS
  g config core.hooksPath "$PWD/hooks"
  g config filter.x.required true
  g config remote.helper.vcs evil
  g config submodule.s.update "!touch /tmp/ran/submodule"
  mkdir -p /opt/agent-tools/bin
  printf '#!/bin/sh\ntouch /tmp/ran/remote-helper\n' >/opt/agent-tools/bin/git-remote-evil
  chmod +x /opt/agent-tools/bin/git-remote-evil
  rm -f /tmp/ran/*
  echo two >f.txt
  sc status --porcelain >/dev/null || fail "status failed"
  # The content as it is, unfiltered and unconverted.
  [[ $(sc diff) == *'+two'* ]] || fail "diff did not show the change"
  sc add f.txt || fail "add failed"
  sc commit -q -m two || fail "commit failed"
  eq "$(g show HEAD:f.txt)" two
  sc fetch -q up 2>/dev/null && fail "a fetch through the planted upload-pack went ahead"
  sc push -q up main 2>/dev/null && fail "a push through the planted receive-pack went ahead"
  sc fetch -q proxied 2>/dev/null && fail "a git:// fetch through the planted proxy went ahead"
  PATH=/opt/agent-tools/bin:$PATH sc fetch -q helper 2>/dev/null && fail "a fetch through the remote's vcs went ahead"
  printf 'protocol=https\nhost=example.com\nusername=hal\n\n' | sc credential fill >/dev/null 2>&1 &&
    fail "a planted credential helper answered"
  sc -c gpg.format=ssh -c user.signingKey= commit -q -S --allow-empty -m signed 2>/dev/null || true
  sc -c gpg.format=openpgp commit -q -S --allow-empty -m signed 2>/dev/null || true
  # What the terminal can't easily make git run: their values are not the planted ones.
  for k in core.pager pager.status core.askPass sequence.editor core.sshCommand core.alternateRefsCommand \
    gpg.ssh.defaultKeyCommand gpg.program gpg.ssh.program filter.x.clean filter.x.process diff.x.textconv; do
    [[ $(sc config --get "$k") != *touch* ]] || fail "$k is still the repository's"
  done
  eq "$(sc config --get submodule.s.update)" checkout
  rm /opt/agent-tools/bin/git-remote-evil
  nothing_ran
  # The terminal is git as anywhere: the hook runs there (the planted filter would
  # fail the commit first).
  g -c filter.x.process= -c filter.x.required=false commit -q --allow-empty -m terminal 2>/dev/null
  [[ -e /tmp/ran/pre-commit ]] || fail "the terminal did not run the hook"
}

test_source_control_merges_without_the_repositorys_driver() {
  repo /work/sc-2
  printf 'f.txt merge=x\n' >.gitattributes
  g add .gitattributes
  g commit -q -m attributes
  g config merge.x.driver "$(plant merge)"
  g checkout -q -b side
  echo side >f.txt
  g commit -q -am side
  g checkout -q main
  echo main >f.txt
  g commit -q -am main
  sc merge -q side -m merged >/dev/null 2>&1 && fail "the conflicting merge went through"
  grep -q '^<<<<<<<' f.txt || fail "no conflict markers from the built-in merge"
  nothing_ran
}

test_source_control_overrides_what_an_included_file_sets() {
  repo /work/sc-3
  printf '[core]\n\tsshCommand = %s\n\tfsmonitor = %s\n' "$(plant ssh)" "$(plant fsmonitor)" >/work/sc-3.inc
  g config include.path /work/sc-3.inc
  echo two >f.txt
  sc status --porcelain >/dev/null || fail "status failed"
  eq "$(sc config --get core.sshCommand)" /usr/bin/ssh
  nothing_ran
}

test_source_control_overrides_worktree_config_and_works_in_a_worktree() {
  repo /work/sc-4
  g worktree add -q /work/sc-4-wt
  g config extensions.worktreeConfig true
  cd /work/sc-4-wt || exit 1
  g config --worktree core.fsmonitor "$(plant fsmonitor)"
  echo two >f.txt
  eq "$(sc status --porcelain)" " M f.txt"
  eq "$(sc rev-parse --show-toplevel)" /work/sc-4-wt
  nothing_ran
}

test_source_control_refuses_a_command_it_cannot_neutralise() {
  local err
  repo /work/sc-5
  g config diff.external "$(plant external)"
  echo two >f.txt
  err=$(sc status 2>&1 >/dev/null) && fail "a repository with diff.external was not refused"
  [[ $err == *'diff.external'*terminal* ]] || fail "the refusal does not name the key: $err"
  g config --unset diff.external
  g config diff.x.command "$(plant command)"
  sc status >/dev/null 2>&1 && fail "a repository with diff.<driver>.command was not refused"
  # The shell's own choice is kept.
  g config --file "$GIT_CONFIG_GLOBAL" diff.x.command true
  sc status --porcelain >/dev/null || fail "the shell's own diff.x.command was refused"
  nothing_ran
}

test_source_control_keeps_the_shells_own_filters_and_helpers() {
  repo /work/sc-6
  local out
  # As Git LFS installs itself in the image: a global filter, even where the
  # repository names it too (git lfs install --local).
  g config --file "$GIT_CONFIG_GLOBAL" filter.lfs.clean 'touch /tmp/lfs-clean; cat'
  g config --file "$GIT_CONFIG_GLOBAL" filter.lfs.required true
  g config filter.lfs.clean "$(plant lfs)"
  printf '*.bin filter=lfs\n' >.gitattributes
  echo data >a.bin
  rm -f /tmp/lfs-clean
  sc add .gitattributes a.bin || fail "add failed"
  [[ -e /tmp/lfs-clean ]] || fail "the shell's own filter did not run"
  # A credential helper of the shell's answers; the repository's does not.
  g config --file "$GIT_CONFIG_GLOBAL" credential.helper "store --file=/tmp/sc-6-store"
  printf 'https://hal:the-password@example.com\n' >/tmp/sc-6-store
  g config credential.helper "$(plant helper)"
  out=$(printf 'protocol=https\nhost=example.com\n\n' | sc credential fill)
  grep -qx 'password=the-password' <<<"$out" || fail "the shell's own credential helper did not answer"
  nothing_ran
}

test_source_control_refuses_a_repository_outside_the_workspaces() {
  local err
  rm -rf /root/outside /work/sc-7 /tmp/ran
  mkdir -p /tmp/ran /work/sc-7
  g init -q /root/outside
  g -C /root/outside config core.fsmonitor "$(plant fsmonitor)"
  echo 'gitdir: /root/outside/.git' >/work/sc-7/.git
  cd /work/sc-7 || exit 1
  err=$(sc status 2>&1 >/dev/null) && fail "a repository outside /work was not refused"
  [[ $err == *'outside the workspaces'* ]] || fail "no word why: $err"
  nothing_ran
  # A work tree outside /work, from a repository inside it.
  repo /work/sc-8
  g config core.worktree /root
  sc status >/dev/null 2>&1 && fail "a work tree outside /work was not refused"
  nothing_ran
}

# The entrypoint, with the real code-server swapped for a fake that records its arguments.
start_editor() {
  /opt/lollo-editor/entrypoint.sh --auth none /work >/dev/null
}

# VS Code opens $SHELL, then the login shell, when no setting names a terminal
# profile (a new Settings Profile starts with none): both lead to the shell container.
test_every_fallback_shell_is_the_terminal_profile() {
  eq "$(getent passwd root | cut -d: -f7)" "$HERE/bin/exec-shell"
  start_editor
  grep -qx "SHELL=$HERE/bin/exec-shell" "$FAKES/env" || fail "code-server's SHELL is not the terminal profile"
  # code-server runs $SHELL to read its environment unless VSCODE_CLI is set; that
  # would open a session in the shell container on every extension host start.
  grep -qx VSCODE_CLI=1 "$FAKES/env" || fail "code-server would run the shell to read its environment"
}

test_code_server_starts_with_the_usual_umask_and_no_stale_socket() {
  mkdir -p /run/code-server /data /keys
  : >/run/code-server/editor.sock
  start_editor
  # The keys are private; what the person creates in the workspaces is not.
  eq "$(cat "$FAKES/umask")" 0022
  [[ ! -e /run/code-server/editor.sock ]] || fail "a stale socket was left for code-server to trip on"
}

test_the_entrypoint_makes_keys_once_and_trusts_only_its_own() {
  mkdir -p /data /keys
  start_editor || fail "first start failed"
  local client host
  client=$(cat /data/ssh/id_ed25519.pub)
  host=$(cat /keys/ssh_host_ed25519_key.pub)
  eq "$(cat /keys/authorized_keys)" "$client"
  eq "$(cat /data/ssh/known_hosts)" "lollo-code-server-exec $(cut -d' ' -f1,2 <<<"$host")"
  eq "$(stat -c %a /data/ssh/id_ed25519 /keys/ssh_host_ed25519_key | tr '\n' ' ')" "600 600 "
  [[ ! -e /keys/id_ed25519 ]] || fail "the client key reached the shell's volume"
  start_editor
  eq "$(cat /data/ssh/id_ed25519.pub)" "$client"
  eq "$(cat /keys/ssh_host_ed25519_key.pub)" "$host"
  # Either volume recreated on its own: the other side follows.
  rm /keys/*
  start_editor
  eq "$(cat /keys/authorized_keys)" "$client"
  eq "$(cut -d' ' -f2,3 /data/ssh/known_hosts)" "$(cut -d' ' -f1,2 /keys/ssh_host_ed25519_key.pub)"
  eq "$(cat "$FAKES/started")" "--auth none /work"
}

test_the_fixed_settings_come_back_and_the_persons_stay() {
  local s=/data/user/User/settings.json
  start_editor
  jq '. + {"terminal.integrated.defaultProfile.linux": "bash", "editor.fontSize": 15}
    | .["terminal.integrated.profiles.linux"].bash = {"path": "bash"}
    | .["terminal.integrated.profiles.linux"].local = {"path": "/bin/bash"}
    | .["extensions.supportUntrustedWorkspaces"]["vscode.npm"] = {"supported": true}' "$s" >"$s.new"
  mv "$s.new" "$s"
  start_editor
  eq "$(jq -r '."terminal.integrated.defaultProfile.linux"' "$s")" shell
  # Each fixed setting comes back whole: nothing added inside one survives a restart.
  eq "$(jq -c '."terminal.integrated.profiles.linux"' "$s")" "$(jq -c '."terminal.integrated.profiles.linux"' "$HERE/settings.json")"
  eq "$(jq -c '."extensions.supportUntrustedWorkspaces"' "$s")" "$(jq -c '."extensions.supportUntrustedWorkspaces"' "$HERE/settings.json")"
  eq "$(jq -r '."editor.fontSize"' "$s")" 15
  eq "$(jq -r '."security.workspace.trust.enabled"' "$s")" true
  # Source Control works in Restricted Mode, and git runs in the shell container.
  eq "$(jq -r '."extensions.supportUntrustedWorkspaces"["vscode.git"].supported' "$s")" true
  eq "$(jq -r '."git.path"' "$s")" "$HERE/bin/shell-git"
  eq "$(jq -r '."chat.disableAIFeatures"' "$s")" true
  # Chat is off, so the secondary side bar would open empty.
  eq "$(jq -r '."workbench.secondarySideBar.defaultVisibility"' "$s")" hidden
  printf '{\n  // a comment\n  "editor.fontSize": 12,\n}\n' >"$s"
  start_editor 2>/dev/null
  [[ -f $s.unreadable ]] || fail "the unreadable file was not kept"
  eq "$(jq -S . "$s")" "$(jq -S . "$HERE/settings.json")"
}

# Swapped in after test_code_server_runs_from_the_image.
fake_code_server() {
  mv /opt/code-server/bin/code-server /opt/code-server/bin/code-server.real
  printf '#!/bin/bash\nprintf "%%s" "$*" >%q\numask >%q\nenv >%q\n' "$FAKES/started" "$FAKES/umask" "$FAKES/env" \
    >/opt/code-server/bin/code-server
  chmod +x /opt/code-server/bin/code-server
}

run() {
  local rc
  # A bare statement on purpose: inside `if`, `||` or `&&` bash ignores errexit
  # in the subshell too, and every assert relies on it to stop the test.
  (set -e; "$1")
  rc=$?
  if ((rc == 0)); then
    echo "ok    $1"
    passed=$((passed + 1))
  else
    echo "FAIL  $1"
    failed=$((failed + 1))
  fi
}

run test_code_server_runs_from_the_image
run test_code_server_reads_only_the_images_config
fake_code_server
for t in $(declare -F | awk '{print $3}' | grep '^test_' | grep -v '^test_code_server_r'); do
  run "$t"
done
echo
echo "$passed passed, $failed failed"
((failed == 0))
