# shellcheck shell=bash
# Shared helpers for lolloctl: messages, env files, config, validation, compose.
# Sourced by lolloctl; expects LOLLO_HOME to be set.

info() { printf '%s\n' "$*" >&2; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

# ── text from containers ─────────────────────────────────────────────────────
# Agents write what lolloctl reads from a stack's containers (agent names, MCP
# server names, error output), so it could hold escape sequences that rewrite
# the operator's terminal, reorder a line or hide words. Before such a value goes
# into a message, every C0 control, DEL and C1 control becomes a visible \xNN,
# and every Unicode format character (category Cf: bidirectional overrides,
# isolates and marks, zero-width characters, the tag block and the rest) a
# visible \u{NNNN}. jq has no category test, so format_ranges lists Cf's ranges
# as of Unicode 17 (U+00AD, U+0600-U+0605, ... U+E0020-U+E007F), in decimal;
# test_printable_format_ranges_match_unicode compares them with Python's
# unicodedata. jq works on code points, so other non-ASCII text stays as it is
# (a byte-wise tr would cut UTF-8 apart: C1's bytes are continuation bytes).
# Interactive sessions (shell, toolbox, compose exec) and logs are not filtered.
# shellcheck disable=SC2016 # jq's own $variables
PRINTABLE_JQ='def hex($w): [recurse(if . >= 16 then (. / 16 | floor) else empty end) | . % 16]
  | reverse | map("0123456789abcdef"[.:. + 1]) | join("")
  | if length < $w then ("0" * ($w - length)) + . else . end;
def format_ranges: [[173,173],[1536,1541],[1564,1564],[1757,1757],[1807,1807],[2192,2193],[2274,2274],[6158,6158],[8203,8207],[8234,8238],
  [8288,8292],[8294,8303],[65279,65279],[65529,65531],[69821,69821],[69837,69837],[78896,78911],[113824,113827],[119155,119162],[917505,917505],[917536,917631]];
def inert($lines): format_ranges as $f | [explode[] as $c
  | if $lines and ($c == 10 or $c == 9) then [$c] | implode
    elif $c < 32 or $c == 127 or ($c >= 128 and $c <= 159) then "\\x" + ($c | hex(2))
    elif $c >= 173 and ($f | any(.[0] <= $c and $c <= .[1])) then "\\u{" + ($c | hex(4)) + "}"
    else [$c] | implode end] | join("");'

# printable VALUE -> VALUE with control and format characters escaped,
# newlines and tabs included, so it stays on one line
printable() {
  jq -rjn --arg s "$1" "$PRINTABLE_JQ"' $s | inert(false)'
}

# printable_text -> stdin with the same escapes, but keeping newlines and tabs:
# for error output of several lines
printable_text() {
  jq -Rrjs "$PRINTABLE_JQ"' inert(true)'
}

# inert_stderr CMD... -> runs CMD with its error output held back, then prints
# that through printable_text; keeps CMD's exit status. For lolloctl's own
# non-interactive calls into the app-server, whose error output agents can write.
inert_stderr() {
  local err rc=0
  err=$(mktemp) || return 1
  "$@" 2>"$err" || rc=$?
  [[ ! -s $err ]] || printable_text <"$err" >&2
  rm -f "$err"
  return "$rc"
}

# ── env files ────────────────────────────────────────────────────────────────
# config.env and stack.env are plain KEY=value files, read by Docker Compose as
# well, so they are parsed here instead of being sourced: nothing in them runs.

# env_get FILE KEY -> prints the value (last occurrence wins); empty if absent.
env_get() {
  [[ -f $1 ]] || return 0
  awk -v k="$2" 'index($0, k "=") == 1 { v = substr($0, length(k) + 2) } END { printf "%s", v }' "$1"
}

# env_has FILE KEY -> success when KEY is present, even with an empty value.
env_has() {
  [[ -f $1 ]] && grep -q "^$2=" "$1"
}

# env_set FILE KEY VALUE -> replaces or appends KEY, keeping the file at 0600.
env_set() {
  local file=$1 key=$2 value=$3 tmp
  [[ $value != *$'\n'* ]] || die "refusing to write a multi-line value for $key"
  tmp=$(mktemp "$file.XXXXXX")
  if [[ -f $file ]]; then
    grep -v "^$key=" "$file" >"$tmp" || true
  fi
  printf '%s=%s\n' "$key" "$value" >>"$tmp"
  chmod 600 "$tmp"
  mv "$tmp" "$file"
}

# env_unset FILE KEY
env_unset() {
  local file=$1 key=$2 tmp
  [[ -f $file ]] || return 0
  tmp=$(mktemp "$file.XXXXXX")
  grep -v "^$key=" "$file" >"$tmp" || true
  chmod 600 "$tmp"
  mv "$tmp" "$file"
}

file_mode() { stat -c '%a' "$1"; }

# version_ge A B -> success when version A >= B
version_ge() { printf '%s\n%s\n' "$2" "$1" | sort -V -C; }

# engine_dns_fixed VERSION -> success when a Docker Engine of VERSION (its
# leading major.minor.patch) has the fix for CVE-2024-29018, which keeps
# internal networks' containers from reaching outside DNS: 23.0.11 on 23.x,
# 25.0.5 on 25.x, 26.0.0 and later; no 24.x release has it
engine_dns_fixed() {
  [[ $1 =~ ^([0-9]+)\.([0-9]+)\.([0-9]+) ]] || return 1
  local major=$((10#${BASH_REMATCH[1]})) v=${BASH_REMATCH[0]}
  case $major in
    23) version_ge "$v" 23.0.11 ;;
    25) version_ge "$v" 25.0.5 ;;
    *) ((major >= 26)) ;;
  esac
}

# ── release mode ─────────────────────────────────────────────────────────────
# The published lolloctl image has a RELEASE file (written by publish.yml):
# its version, the Lettuce tag it was tested with, and the full name of each
# published image. A clone has none, and builds every image itself (lib/DESIGN.md).
release_file() { printf '%s/RELEASE' "$LOLLO_HOME"; }
release_mode() { [[ -f $(release_file) ]]; }
release_get() { env_get "$(release_file)" "$1"; }

# stdin_is_terminal -> success when the operator types into stdin. In release
# mode the wrapper gives the container a terminal only when stdout is one too,
# and says so in LOLLOCTL_STDIN_TTY when only stdin is (`apply | tee log`).
stdin_is_terminal() {
  [[ -t 0 ]] || { release_mode && [[ ${LOLLOCTL_STDIN_TTY:-} == 1 ]]; }
}

# published_images -> "<image> <context> <shared context or -> <services or ->" per
# image publish.yml publishes, from release/images
published_images() { awk '!/^[[:space:]]*(#|$)/ { print $1, $2, $3, $4 }' "$LOLLO_HOME/release/images"; }

# release_key IMAGE -> its key in RELEASE and the overlays' variable: vault -> LOLLO_IMAGE_VAULT
release_key() { printf 'LOLLO_IMAGE_%s' "$(tr 'a-z-' 'A-Z_' <<<"$1")"; }

# image_name IMAGE -> the name the stacks use for it: RELEASE's in release mode,
# else the one a clone builds, lollo-IMAGE:local
image_name() {
  local n
  if release_mode; then
    n=$(release_get "$(release_key "$1")")
    [[ -n $n ]] || die "RELEASE names no $(release_key "$1")"
    printf '%s' "$n"
  else
    printf 'lollo-%s:local' "$1"
  fi
}

# ── paths and config ─────────────────────────────────────────────────────────
# LOLLO_HOME is the code; LOLLO_DATA (resolve_data_dir) the instance's data.
config_file() { printf '%s/config.env' "$LOLLO_DATA"; }
upstream_root() { printf '%s/upstream' "$LOLLO_DATA"; }
upstream_dir() { printf '%s/%s' "$(upstream_root)" "$(cfg LETTUCE_REF)"; }
token_file() { printf '%s/.secrets/cloudflare-api-token' "$LOLLO_DATA"; }
# The mail screen's model key, beside the Cloudflare token (mail_screen_key).
mail_screen_key_file() { printf '%s/.secrets/mail-screen-api-key' "$LOLLO_DATA"; }
stack_dir() { printf '%s/stacks/%s' "$LOLLO_DATA" "$1"; }
stack_env() { printf '%s/stacks/%s/stack.env' "$LOLLO_DATA" "$1"; }
stacks_conf() { printf '%s/stacks.conf' "$LOLLO_DATA"; }

# resolve_data_dir -> sets LOLLO_DATA. In release mode the wrapper passes it
# (its own directory's parent). From a clone it is the clone's data/ unless set,
# so a clone or a worktree never reaches the real stacks by default, and it
# refuses a data directory a release runs: a branch's code and images would
# recreate people's stacks and lock every vault.
resolve_data_dir() {
  if release_mode; then
    [[ -n ${LOLLO_DATA:-} ]] || die "LOLLO_DATA is not set; run lolloctl through its wrapper, bin/lolloctl in the data directory"
  else
    LOLLO_DATA=${LOLLO_DATA:-$LOLLO_HOME/data}
  fi
  [[ $LOLLO_DATA == /* ]] || die "LOLLO_DATA must be an absolute path: $LOLLO_DATA"
  LOLLO_DATA=$(realpath -m -- "$LOLLO_DATA")
  if ! release_mode && [[ -e $LOLLO_DATA/bin/lolloctl ]]; then
    die "$LOLLO_DATA is run by a released lolloctl ($LOLLO_DATA/bin/lolloctl); a clone may not use it"
  fi
}

# ── the same-path check (release mode) ───────────────────────────────────────
# lolloctl tells Docker to mount host paths; Docker reads them on the host,
# not in lolloctl's container. So every host path lolloctl uses must be
# mounted into its container at the same path, or Docker would create an empty,
# root-owned directory in its place and a stack would start with no data.
# BIND_MOUNTS holds this container's bind destinations once check_mounts ran.
BIND_MOUNTS=""

# check_mounts -> in release mode, reads this container's own mounts (one API
# call) and dies unless every bind mount has the same source and destination
# and LOLLO_DATA is one of them, holding the wrapper (bin/lolloctl), which an
# empty directory Docker made in its place cannot. Not its owner: the wrapper
# checked that on the host, and in Docker's VM on macOS a share reports another
# (Colima's virtiofs: whoever looked first, root when Docker starts a container).
# It fails closed: no container found, no run.
check_mounts() {
  local mounts bad
  release_mode || return 0
  mounts=$(host_docker inspect --format '{{json .Mounts}}' "$HOSTNAME" 2>/dev/null) ||
    die "could not read this container's mounts (docker inspect $HOSTNAME); run lolloctl through its wrapper, which never sets --hostname"
  bad=$(jq -r '[.[] | select(.Type == "bind" and .Source != .Destination) | "\(.Source) at \(.Destination)"] | join(", ")' <<<"$mounts") ||
    die "could not read this container's mounts"
  [[ -z $bad ]] || die "host paths must be mounted at the same path inside lolloctl's container; these are not: $bad"
  BIND_MOUNTS=$(jq -r '.[] | select(.Type == "bind") | .Destination' <<<"$mounts")
  if [[ ! -f $LOLLO_DATA/bin/lolloctl ]] || ! grep -qxF -- "$LOLLO_DATA" <<<"$BIND_MOUNTS"; then
    die "$LOLLO_DATA is not mounted into lolloctl's container at the same path (no bin/lolloctl in it); run lolloctl through its wrapper"
  fi
}

# require_mounted PATH -> in release mode, dies unless PATH is at or below one
# of this container's bind mounts (the wrapper mounts backup's and receipts'
# destinations, and the backup restore reads); always passes from a clone
require_mounted() {
  local m p
  release_mode || return 0
  p=$(realpath -m -- "$1")
  while IFS= read -r m; do
    [[ -n $m && ($p == "$m" || $p == "${m%/}"/*) ]] && return 0
  done <<<"$BIND_MOUNTS"
  die "$p is not mounted into lolloctl's container; the wrapper mounts the directory you name, so name an existing one"
}

# ── stacks.conf ──────────────────────────────────────────────────────────────
# Who has a stack, with which addresses and, optionally, its own profile list:
# "<name> <email>[,<email>...] [<profile>,<profile>...]" per line, # comments.
# Parsed here, never sourced; `apply` makes the stacks match it, and add,
# users, profiles and remove keep it in step, so apply never undoes them. A
# line without a list follows the default, config.env's PROFILES.

conf_create() {
  local f
  f=$(stacks_conf)
  (umask 077 && mkdir -p "$LOLLO_DATA" && cat >"$f" <<'EOF'
# Who has a stack, one per line: <name> <email>[,<email>...] [<profile>,...]
# The profile list is optional: without it the stack runs config.env's
# PROFILES, with it that list instead (lolloctl profiles <name> <list>).
# `lolloctl apply` makes the stacks match this file; `add`, `users`,
# `profiles` and `remove` keep it in step. A stack missing here is reported,
# never removed.
#alfred  alfred@gmail.com
#hal     hal@example.com  cloudflared,lollo-pipelock,lollo-code-server
EOF
  )
}

# conf_entries -> "<name> <emails> [<profiles>]" per stack in stacks.conf,
# normalised; dies on a malformed line or a name listed twice
conf_entries() {
  local f line name emails profiles rest seen=" "
  f=$(stacks_conf)
  [[ -f $f ]] || return 0
  while IFS= read -r line || [[ -n $line ]]; do
    line=${line%%#*}
    read -r name emails profiles rest <<<"$line"
    [[ -n $name ]] || continue
    [[ -n $emails && -z $rest ]] || die "stacks.conf: expected '<name> <email>[,<email>...] [<profile>,<profile>...]': $line"
    (validate_name "$name") 2>/dev/null || die "stacks.conf: invalid stack name '$name'"
    [[ $seen != *" $name "* ]] || die "stacks.conf: '$name' is listed twice"
    seen+="$name "
    emails=$(normalise_emails "$emails") || die "stacks.conf: $name: bad email address in: $line"
    if [[ -n $profiles ]]; then
      profiles=$(normalise_profiles "$profiles") || die "stacks.conf: $name: bad profile list in: $line"
      printf '%s %s %s\n' "$name" "$emails" "$profiles"
    else
      printf '%s %s\n' "$name" "$emails"
    fi
  done <"$f"
}

# conf_set NAME EMAILS [PROFILES] -> the line for NAME says EMAILS (added when
# missing). With two arguments it keeps the line's profile list; with a third
# it sets it, and an empty one drops it (the stack follows the default).
conf_set() {
  local f tmp keep=1 p=""
  if (($# > 2)); then
    keep=0
    p=$3
  fi
  f=$(stacks_conf)
  [[ -f $f ]] || conf_create
  tmp=$(mktemp "$f.XXXXXX") || return 1
  if ! { awk -v n="$1" -v e="$2" -v keep="$keep" -v p="$p" '
    { l = $0; sub(/#.*/, "", l); split(l, w, /[[:space:]]+/); o = (w[1] == "" ? 1 : 0)
      split($0, x, /[[:space:]]+/); k = (x[1] == "" ? x[2] : x[1]) }
    k == n && !done { q = (keep ? w[3 + o] : p); print n "  " e (q == "" ? "" : "  " q); done = 1; next }
    k == n { next } { print }
    END { if (!done) print n "  " e (p == "" ? "" : "  " p) }' "$f" >"$tmp" && chmod 600 "$tmp" && mv -f "$tmp" "$f"; }; then
    rm -f "$tmp"
    return 1
  fi
}

# conf_own_profiles NAME -> the stack's own list in stacks.conf; nothing when it
# follows the default or is not listed. Dies on a malformed stacks.conf.
conf_own_profiles() {
  local entries
  entries=$(conf_entries) || exit 1
  awk -v n="$1" '$1 == n { print $3 }' <<<"$entries"
}

# default_profiles -> config.env's PROFILES without the spaces a hand edit may
# leave (as `profiles` writes it), so apply and add never copy them into a
# stack.env; dies on a bad name. Which profiles may run together stays
# check_stack's, which names the stack.
default_profiles() {
  local IFS=, p out=()
  for p in $(cfg PROFILES); do
    p=$(printf '%s' "$p" | tr -d '[:space:]')
    [[ -n $p ]] || continue
    [[ $p =~ ^[a-z][a-z0-9_-]*$ ]] || die "PROFILES in config.env is not a valid profile list: invalid profile name '$p'"
    out+=("$p")
  done
  printf '%s' "${out[*]}"
}

# stack_profiles NAME -> the list the stack should run: its own list in
# stacks.conf, else the default, config.env's PROFILES. stack.env's
# COMPOSE_PROFILES holds the copy Compose reads; check_stack compares the two.
stack_profiles() {
  local own
  own=$(conf_own_profiles "$1") || exit 1
  if [[ -n $own ]]; then
    printf '%s' "$own"
  else
    default_profiles
  fi
}

# any_stack_has PROFILE -> success when some complete stack on this host runs
# PROFILE: what is shared (the document tools' Gotenberg and volume) runs while
# one does. A stack without CF_DNS_RECORD_ID (removed but kept, or an add that
# stopped part-way) runs nothing, so it does not count.
any_stack_has() {
  local n
  for n in $(list_stacks); do
    [[ -n $(env_get "$(stack_env "$n")" CF_DNS_RECORD_ID) ]] || continue
    has_profile "$(env_get "$(stack_env "$n")" COMPOSE_PROFILES)" "$1" && return 0
  done
  return 1
}

# profiles_source NAME -> where the stack's list comes from, for messages
profiles_source() {
  local own
  own=$(conf_own_profiles "$1") || exit 1
  if [[ -n $own ]]; then printf 'its own, in stacks.conf'; else printf "the default, config.env's PROFILES"; fi
}

# profiles_command NAME LIST -> the command that gives the stack LIST: the
# default form for a stack that follows the default, the stack's own otherwise
profiles_command() {
  local own
  own=$(conf_own_profiles "$1") || exit 1
  if [[ -n $own ]]; then printf 'lolloctl profiles %s %s' "$1" "$2"; else printf 'lolloctl profiles %s' "$2"; fi
}

# conf_set_profiles NAME LIST -> NAME's line gets LIST as its own list, or none
# with an empty LIST; a stack missing from stacks.conf gets a line with the
# addresses its stack.env admits
conf_set_profiles() {
  local entries emails
  entries=$(conf_entries) || exit 1
  emails=$(awk -v n="$1" '$1 == n { print $2 }' <<<"$entries")
  [[ -n $emails ]] || emails=$(env_get "$(stack_env "$1")" ALLOWED_USERS)
  [[ -n $emails ]] || return 1
  conf_set "$1" "$emails" "$2"
}

# conf_unset NAME -> drops NAME's line
conf_unset() {
  local f tmp
  f=$(stacks_conf)
  [[ -f $f ]] || return 0
  tmp=$(mktemp "$f.XXXXXX") || return 1
  if ! { awk -v n="$1" '{ split($0, w, /[[:space:]]+/); k = (w[1] == "" ? w[2] : w[1]) } k != n { print }' "$f" >"$tmp" &&
    chmod 600 "$tmp" && mv -f "$tmp" "$f"; }; then
    rm -f "$tmp"
    return 1
  fi
}

# inside PATH DIR -> success when PATH is DIR or below it
inside() {
  local p
  p=$(realpath -m -- "$1")
  [[ $p == "$2" || $p == "${2%/}"/* ]]
}

# cfg KEY -> value from config.env
cfg() { env_get "$(config_file)" "$1"; }

# A Lettuce tag: it names a directory under upstream/ and goes into a URL.
TAG_RE='^[A-Za-z0-9][A-Za-z0-9._-]*$'

require_config() {
  local f
  f=$(config_file)
  [[ -f $f ]] || die "no config.env in $LOLLO_DATA; run: lolloctl init"
  [[ $(file_mode "$f") == 600 ]] || die "config.env must be mode 600 (chmod 600 $f)"
  [[ -n $(cfg DOMAIN) && $(cfg DOMAIN) != example.com ]] || die "set DOMAIN in config.env"
  has_profile "$(cfg PROFILES)" cloudflared || die "PROFILES in config.env must contain cloudflared"
  check_required_profiles
  [[ $(cfg LETTUCE_REF) =~ $TAG_RE ]] || die "LETTUCE_REF in config.env is not a tag: '$(cfg LETTUCE_REF)'"
  upstream_repo >/dev/null
}

require_initialised() {
  require_config
  local k
  for k in CF_ACCOUNT_ID CF_ZONE_ID CF_TEAM_DOMAIN CF_GOOGLE_IDP_ID; do
    [[ -n $(cfg "$k") ]] || die "$k is empty; run: lolloctl init"
  done
  [[ -f $(upstream_dir)/docker/compose.yml ]] || die "Lettuce $(cfg LETTUCE_REF) is not in $(upstream_root); run: lolloctl init"
}

# ── upstream Lettuce ─────────────────────────────────────────────────────────
# upstream_repo -> "owner/repo" of LETTUCE_REPO, which must be on GitHub
upstream_repo() {
  local r
  r=$(cfg LETTUCE_REPO)
  [[ $r =~ ^https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$ ]] ||
    die "LETTUCE_REPO must be https://github.com/<owner>/<repo>: '$r'"
  r=${BASH_REMATCH[1]}/${BASH_REMATCH[2]}
  printf '%s' "${r%.git}"
}

# fetch_upstream TAG -> Lettuce's source at TAG in upstream/TAG/, from GitHub's
# archive of the tag. Kept whole: sync_skills reads docker/agent-skills/, and a
# host upstream publishes no images for builds them from it (the BFF's context
# is the repository root). Unpacked beside it, then renamed, so a directory
# under that name is always complete.
fetch_upstream() {
  local tag=$1 repo root dst part tgz
  [[ $tag =~ $TAG_RE ]] || die "not a tag: '$tag'"
  repo=$(upstream_repo)
  root=$(upstream_root)
  dst=$root/$tag
  [[ -f $dst/docker/compose.yml ]] && return 0
  part=$dst.partial
  tgz=$root/.$tag.tar.gz
  (umask 077 && mkdir -p "$root")
  rm -rf -- "$part" "$tgz"
  info "downloading Lettuce $tag from github.com/$repo"
  curl -fsSL --proto '=https' -o "$tgz" "https://github.com/$repo/archive/refs/tags/$tag.tar.gz" </dev/null ||
    die "could not download Lettuce $tag (is it a tag of $(cfg LETTUCE_REPO)?)"
  mkdir -p "$part"
  tar -xzf "$tgz" -C "$part" --strip-components=1 --no-same-owner || {
    rm -rf -- "$part" "$tgz"
    die "could not unpack Lettuce $tag"
  }
  rm -f -- "$tgz"
  [[ -f $part/docker/compose.yml ]] || {
    rm -rf -- "$part"
    die "Lettuce $tag has no docker/compose.yml"
  }
  rm -rf -- "$dst"
  mv -- "$part" "$dst"
}

# prune_upstream KEEP -> removes every other tag's source
prune_upstream() {
  local d
  for d in "$(upstream_root)"/*/; do
    d=${d%/}
    [[ -d $d && ${d##*/} != "$1" ]] || continue
    rm -rf -- "$d"
  done
}

# host_platform -> the Docker Engine's platform, e.g. linux/amd64
host_platform() { host_docker version --format '{{.Server.Os}}/{{.Server.Arch}}'; }

# upstream_image_ns -> the registry namespace of LETTUCE_REPO's owner when it
# publishes the app-server of LETTUCE_REF for this host's platform, else nothing
# (upstream's images are then built on this host). Upstream publishes them for
# linux/amd64 only today. Only the registry's own "no" counts as not published:
# "manifest unknown" (no such tag) or "denied" (GHCR's answer for a repository
# it does not have, as for a fork that publishes nothing). Any other failure
# (the network, a rate limit, Docker itself) returns 1 with the reason, so a
# passing outage never switches every stack to building upstream's images.
upstream_image_ns() {
  local repo ns platform image out found
  repo=$(upstream_repo)
  ns=ghcr.io/$(tr '[:upper:]' '[:lower:]' <<<"${repo%%/*}")/
  platform=$(host_platform 2>&1) || {
    printf 'could not read the Docker Engine platform: %s\n' "$platform" >&2
    return 1
  }
  image=${ns}lettuce-app-server:$(cfg LETTUCE_REF)
  if ! out=$(host_docker manifest inspect -v "$image" 2>&1); then
    if grep -qiE 'manifest unknown|denied' <<<"$out"; then return 0; fi
    printf 'could not ask %s whether %s is published: %s\n' "${ns%/}" "$image" "$(tail -n 1 <<<"$out")" >&2
    return 1
  fi
  found=$(jq -r --arg p "$platform" '[if type == "array" then .[] else . end | .Descriptor.platform // empty
    | "\(.os)/\(.architecture)"] | index($p) // empty' <<<"$out" 2>/dev/null) || found=""
  [[ -z $found ]] || printf '%s' "$ns"
}

# sync_upstream_images -> LETTA_IMAGE_NS in config.env: whether upstream's images
# are pulled (and from where) or built here, looked up once per tag. A failed
# lookup changes nothing and stops the command.
sync_upstream_images() {
  local ns
  ns=$(upstream_image_ns) || die "LETTA_IMAGE_NS is unchanged; check the network and run the same command again"
  env_set "$(config_file)" LETTA_IMAGE_NS "$ns"
  if [[ -n $ns ]]; then
    info "Lettuce's images: pulled from ${ns%/}"
  else
    info "Lettuce's images: none published for $(host_platform 2>/dev/null || echo this host) at $(cfg LETTUCE_REF); they are built here"
  fi
}

# app_server_image -> the app-server's image name: upstream's compose.yml names
# it ${LETTA_IMAGE_NS}lettuce-app-server and tags it with its release (an
# upstream seam; check_images compares it with the render)
app_server_image() { printf '%slettuce-app-server:%s' "$(cfg LETTA_IMAGE_NS)" "$(cfg LETTUCE_REF)"; }

# has_profile "a,b,c" b -> exact comma-delimited token match, like upstream's BFF.
has_profile() {
  local IFS=, p
  for p in $1; do
    [[ $p == "$2" ]] && return 0
  done
  return 1
}

# required_profiles -> the host minimum, config.env's REQUIRED_PROFILES: the
# profiles the default and every stack's list must hold. A config.env without
# the key (every install from before it), or no config.env, means cloudflared;
# lolloctl never writes the key into an existing config.env.
required_profiles() {
  if [[ -n ${LOLLO_DATA:-} ]] && env_has "$(config_file)" REQUIRED_PROFILES; then
    env_get "$(config_file)" REQUIRED_PROFILES
  else
    printf cloudflared
  fi
}

# check_required_profiles -> dies unless REQUIRED_PROFILES is a list of profile
# names holding cloudflared. Not whether the default holds it: an operator who
# raised the minimum by hand sets the default with `profiles`, which needs
# config.env to load, and check_stack refuses each stack below it meanwhile.
check_required_profiles() {
  local IFS=, p req
  req=$(required_profiles)
  for p in $req; do
    [[ $p =~ ^[a-z][a-z0-9_-]*$ ]] || die "REQUIRED_PROFILES in config.env: invalid profile name '$p'"
  done
  has_profile "$req" cloudflared || die "REQUIRED_PROFILES in config.env must contain cloudflared"
}

# missing_required LIST -> the profiles of the host minimum LIST lacks,
# comma-separated; nothing when it holds them all
missing_required() {
  local IFS=, p out=()
  for p in $(required_profiles); do
    has_profile "$1" "$p" || out+=("$p")
  done
  printf '%s' "${out[*]}"
}

# require_minimum LIST -> dies when LIST lacks a profile of the host minimum.
# Apart from normalise_profiles, so stacks.conf still parses after an operator
# raised the minimum by hand: `profiles` then sets the lists that lack it.
require_minimum() {
  local m
  m=$(missing_required "$1")
  [[ -z $m ]] || die "the profile list $1 lacks $m, which REQUIRED_PROFILES in config.env requires (the host minimum; change it there)"
}

# normalise_profiles "cloudflared, search" -> "cloudflared,search" (dies on a bad
# name, a duplicate, or a list without cloudflared)
normalise_profiles() {
  local IFS=, p out=()
  for p in $1; do
    p=$(printf '%s' "$p" | tr -d '[:space:]')
    [[ -z $p ]] && continue
    [[ $p =~ ^[a-z][a-z0-9_-]*$ ]] || die "invalid profile name '$p'"
    if ((${#out[@]})) && has_profile "${out[*]}" "$p"; then
      die "profile '$p' is listed twice"
    fi
    out+=("$p")
  done
  if ((${#out[@]} == 0)) || ! has_profile "${out[*]}" cloudflared; then
    die "the profile list must contain cloudflared"
  fi
  p=$(profile_unmet "${out[*]}")
  [[ -z $p ]] || die "$p"
  printf '%s' "${out[*]}"
}

# The issue that tracks what lollo-pipelock's enforced way out cannot carry yet
# (the messaging channels, the remote pi worker), named where they are refused or documented.
EGRESS_GAPS_ISSUE=https://github.com/dmarcelino/lollo-rozzo/issues/111

# channel_profiles "a,b,c" -> the list's messaging channels, as a message names
# them ("telegram profile", "slack and whatsapp profiles"); nothing without one.
# One container, channel-gateway, runs them all, and none of their clients
# (grammy, Slack's, Baileys) follows the proxy variables.
channel_profiles() {
  local p names=''
  for p in telegram slack whatsapp; do
    has_profile "$1" "$p" || continue
    names+="${names:+ and }$p"
  done
  case $names in
    '') ;;
    *' and '*) printf '%s profiles' "$names" ;;
    *) printf '%s profile' "$names" ;;
  esac
}

# profile_unmet "a,b,c" -> why a profile in the list cannot run without another
# that is missing, or beside another; nothing when the list can run
profile_unmet() {
  if has_profile "$1" lollo-gmail-triggers && ! has_profile "$1" google; then
    printf 'the lollo-gmail-triggers profile needs google (it uses the connection made in Settings -> Google)'
  elif has_profile "$1" lollo-browser && ! has_profile "$1" lollo-pipelock; then
    printf "the lollo-browser profile needs lollo-pipelock (agents that drive a browser holding sign-ins leave the stack only through pipelock)"
  elif has_profile "$1" lollo-pipelock && [[ -n $(channel_profiles "$1") ]]; then
    # With lollo-pipelock the namespace channel-gateway shares has no way out
    # but the proxy, which the channels' clients ignore.
    printf 'the %s cannot run with lollo-pipelock yet: a messaging channel cannot reach its service through pipelock, the only way out of the app-server'"'"'s network namespace with that profile; drop one or the other (%s)' "$(channel_profiles "$1")" "$EGRESS_GAPS_ISSUE"
  fi
}

# google_redirect_uri NAME -> the OAuth redirect URI that stack's Settings -> Google
# uses; upstream derives it from PUBLIC_ORIGIN.
google_redirect_uri() {
  printf '%s/api/google/oauth/callback' "$(env_get "$(stack_env "$1")" PUBLIC_ORIGIN)"
}

# ── validation ───────────────────────────────────────────────────────────────
validate_name() {
  [[ $1 =~ ^[a-z][a-z0-9-]{0,19}$ && $1 != *- ]] ||
    die "invalid stack name '$1': lowercase letters, digits and '-', start with a letter, max 20 chars"
}

# normalise_emails "A@x.com, b@y.org" -> "a@x.com,b@y.org" (dies on a bad address)
normalise_emails() {
  local IFS=, e out=()
  for e in $1; do
    e=$(printf '%s' "$e" | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]')
    [[ -z $e ]] && continue
    [[ $e =~ ^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$ ]] || die "invalid email address '$e'"
    out+=("$e")
  done
  ((${#out[@]})) || die "at least one email address is required"
  printf '%s' "${out[*]}"
}

list_stacks() {
  local d
  for d in "$LOLLO_DATA"/stacks/*/stack.env; do
    [[ -f $d ]] || continue
    d=${d%/stack.env}
    printf '%s\n' "${d##*/}"
  done
}

require_stack() {
  [[ -f $(stack_env "$1") ]] || die "no stack named '$1' (see: lolloctl list)"
}

# expand_targets NAME|all -> stack names, one per line
expand_targets() {
  if [[ $1 == all ]]; then
    list_stacks
  else
    validate_name "$1"
    require_stack "$1"
    printf '%s\n' "$1"
  fi
}

# ── compose ──────────────────────────────────────────────────────────────────
# compose NAME ARGS... -> docker compose for one stack. An environment of
# compose_env's own (like `env -i`) keeps variables exported in the caller's
# shell from overriding stack.env, and the explicit
# --env-file stops Compose from reading any upstream/docker/.env.
compose() { compose_env "$(stack_env "$1")" "$@"; }

# direct_entry ENTRY -> ENTRY as pipelock's lists take it (lower case, its
# port dropped), or fails when it is not a host name, a .domain suffix, an IPv4
# or IPv6 address, or a CIDR range of one
direct_entry() {
  local h=${1,,} bits='' max o
  if [[ $h =~ ^\[([0-9a-f:.]+)\](:[0-9]{1,5})?$ ]]; then
    h=${BASH_REMATCH[1]} # [IPv6] or [IPv6]:port
  elif [[ $h != *:*:* && $h =~ ^(.+):[0-9]{1,5}$ ]]; then
    h=${BASH_REMATCH[1]} # host:port or IPv4:port
  fi
  if [[ $h == */* ]]; then
    bits=${h##*/} h=${h%/*}
    [[ $bits =~ ^[0-9]{1,3}$ ]] || return 1
  fi
  if [[ $h =~ ^[0-9.]+$ ]]; then
    [[ $h =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
    local octets=("${BASH_REMATCH[@]:1}")
    for o in "${octets[@]}"; do ((10#$o <= 255)) || return 1; done
    # Without leading zeros, which pipelock's parser refuses (010.0.0.5).
    h=$((10#${octets[0]})).$((10#${octets[1]})).$((10#${octets[2]})).$((10#${octets[3]}))
    max=32
  elif [[ $h == *:* ]]; then
    # Hex groups of 1 to 4 digits; "::" at most once, standing for the rest.
    [[ $h =~ ^[0-9a-f:]+$ && $h != *:::* ]] || return 1
    o=${h//::/}
    ((${#h} - ${#o} <= 2)) || return 1
    if [[ $h == *::* ]]; then
      [[ $h =~ ^(([0-9a-f]{1,4}:)*[0-9a-f]{1,4})?::(([0-9a-f]{1,4}:)*[0-9a-f]{1,4})?$ ]] || return 1
    else
      [[ $h =~ ^([0-9a-f]{1,4}:){7}[0-9a-f]{1,4}$ ]] || return 1
    fi
    max=128
  else
    [[ -z $bits && $h =~ ^\.?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$ ]] || return 1
  fi
  if [[ -n $bits ]]; then
    ((10#$bits <= max)) || return 1
    h+=/$((10#$bits))
  fi
  printf '%s' "$h"
}

# pipelock_direct NAME ENV_FILE -> the private destinations the agents'
# pipelock may reach (agents-leave-only-through-pipelock), comma-separated,
# without duplicates, maybe none: host.docker.internal (a model server on the
# host) when config.env's PIPELOCK_HOST is yes or missing (an install from
# before the setting; `up` writes yes into it), then config.env's
# PIPELOCK_DIRECT for every stack, then the stack's own. Dies on a PIPELOCK_HOST
# other than yes or no. compose_env passes it as PIPELOCK_ALLOW_PRIVATE to
# lollo-pipelock only, never to the browser's pipelock. Each entry goes through
# direct_entry: a port is accepted and dropped, since pipelock's lists match
# hosts, not ports; dies on anything else (a *, a URL, a bad range).
pipelock_direct() {
  local name=$1 env_file=$2 list e h parts out=() o dup host=yes
  if env_has "$(config_file)" PIPELOCK_HOST; then host=$(cfg PIPELOCK_HOST); fi
  case $host in
    yes) out=(host.docker.internal) ;;
    no) ;;
    *) die "config.env: PIPELOCK_HOST is yes or no, not '$(printable "$host")'" ;;
  esac
  for list in "$(cfg PIPELOCK_DIRECT)" "$(env_get "$env_file" PIPELOCK_DIRECT)"; do
    [[ -n $list ]] || continue
    [[ $list != ,* && $list != *, && $list != *,,* ]] ||
      die "$name: PIPELOCK_DIRECT has an empty entry: '$(printable "$list")'"
    IFS=, read -ra parts <<<"$list"
    for e in "${parts[@]}"; do
      h=$(direct_entry "$e") ||
        die "$name: PIPELOCK_DIRECT entries are host names, .domain suffixes, IP addresses or CIDR ranges, with an optional port; not '$(printable "$e")'"
      dup=
      for o in "${out[@]}"; do [[ $o != "$h" ]] || dup=1; done
      [[ -n $dup ]] || out+=("$h")
    done
  done
  (IFS=, && printf '%s' "${out[*]}")
}

# A host name with at least one dot, as the deny list holds them, and the most
# entries pipelock's entrypoint and the engine's launcher take.
DENY_HOST_RE='^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$'
DENY_HOSTS_MAX=500

# stack_hosts ENV_FILE -> the stack's Lettuce host (PUBLIC_ORIGIN's), its lollo
# host (LOLLO_HOSTNAME), its Mini Apps host (APPS_HOSTNAME) and its Access team
# domain (<CF_ACCESS_TEAM_DOMAIN>.cloudflareaccess.com), lower case, one per
# line; a value it lacks is left out
stack_hosts() {
  local h
  h=$(env_get "$1" PUBLIC_ORIGIN)
  h=${h#*://}
  h=${h%%/*}
  h=${h%%:*}
  [[ -z $h ]] || printf '%s\n' "${h,,}"
  h=$(env_get "$1" LOLLO_HOSTNAME)
  [[ -z $h ]] || printf '%s\n' "${h,,}"
  h=$(env_get "$1" APPS_HOSTNAME)
  [[ -z $h ]] || printf '%s\n' "${h,,}"
  h=$(env_get "$1" CF_ACCESS_TEAM_DOMAIN)
  [[ -z $h ]] || printf '%s.cloudflareaccess.com\n' "${h,,}"
}

# deny_hosts [ENV_FILE] -> the hosts no agent may reach through pipelock nor
# open in the browser (agent-cannot-be-the-person): the Lettuce and lollo hosts
# of every stack on this host and of ENV_FILE (a stack being rendered), and the
# Access team domain, sorted, comma-separated. An agent's browser task holding
# the person's Google session would otherwise complete their Access sign-in.
# Read from each stack.env and config.env, never handed to Compose from
# stack.env (compose_env passes it as LOLLO_DENY_HOSTS). Every Compose call
# needs it, so a bad value never stops one: an empty team, or a value that is
# not a host name, is left out with a warning, and check_browser refuses to
# start a browser whose own stack's hosts are not all on the list.
deny_hosts() {
  local team s h hosts=() ok=()
  team=$(cfg CF_TEAM_DOMAIN)
  [[ -n $team ]] || warn "CF_TEAM_DOMAIN is empty, so the browser cannot be kept off the Access sign-in; run: lolloctl init"
  mapfile -t hosts < <({
    [[ -z $team ]] || printf '%s.cloudflareaccess.com\n' "${team,,}"
    while read -r s; do
      stack_hosts "$(stack_env "$s")"
    done < <(list_stacks)
    [[ -z ${1:-} ]] || stack_hosts "$1"
  } | LC_ALL=C sort -u)
  for h in "${hosts[@]}"; do
    if [[ $h =~ $DENY_HOST_RE ]]; then
      ok+=("$h")
    else
      warn "'$(printable "$h")' is not a host name, so pipelock and the browser cannot refuse it; check PUBLIC_ORIGIN, LOLLO_HOSTNAME and CF_ACCESS_TEAM_DOMAIN in the stacks' stack.env"
    fi
  done
  ((${#ok[@]} <= DENY_HOSTS_MAX)) || die "more than $DENY_HOSTS_MAX hosts to deny; pipelock and the browser refuse a longer list"
  (IFS=, && printf '%s' "${ok[*]}")
}

# compose_env ENV_FILE NAME ARGS... -> `compose`, reading ENV_FILE in place of
# the stack's stack.env (check_stack renders a profile list before it is written)
compose_env() {
  local env_file=$1 name=$2 up profiles img direct deny key k extra=() vars=()
  shift 2
  up=$(upstream_dir)
  profiles=$(env_get "$env_file" COMPOSE_PROFILES)
  # Every stack's hosts and the Access team domain, for pipelock and the browser
  # (compose/pipelock.yml, compose/browser.yml); lolloctl's, never stack.env's.
  deny=$(deny_hosts "$env_file") || exit 1
  vars+=(LOLLO_DENY_HOSTS="$deny")
  # The overlays' build contexts are under the code, which upstream/ is not
  # under; the shell's image builds FROM the app-server's, by name; upstream's
  # own switch, LETTA_IMAGE_NS, is global (init and upgrade set it). In release
  # mode each published lollo image is named by RELEASE; from a clone, the
  # overlays' defaults name the local builds. All lolloctl's, never stack.env's:
  # Compose prefers them to the --env-file's, so nothing there can go stale.
  vars+=(LOLLO_HOME="$LOLLO_HOME" APP_SERVER_IMAGE="$(app_server_image)" LETTA_IMAGE_NS="$(cfg LETTA_IMAGE_NS)")
  if release_mode; then
    while read -r img _; do
      vars+=("$(release_key "$img")=$(image_name "$img")")
    done < <(published_images)
  fi
  # Only with the profile: without it, no container gets a proxy setting. The
  # private destinations only the agents' pipelock may reach, lolloctl's.
  if has_profile "$profiles" lollo-pipelock; then
    extra+=(-f "$LOLLO_HOME/compose/pipelock-proxy.yml")
    direct=$(pipelock_direct "$name" "$env_file") || exit 1
    vars+=(PIPELOCK_ALLOW_PRIVATE="$direct")
  fi
  # Only with the profile: without it, the app-server has no doc-tools mount or
  # network. After pipelock-proxy.yml, whose list of the app-server's networks
  # replaces the others, so this one is added back. The values are lolloctl's,
  # never stack.env's.
  if has_profile "$profiles" lollo-doc-tools; then
    extra+=(-f "$LOLLO_HOME/compose/doc-tools.yml")
    vars+=(DOC_TOOLS_NETWORK="$(doc_tools_network "$name")" DOC_TOOLS_VOLUME="$(doc_tools_volume)")
  fi
  # The mail screen's model (compose/mail-screen.yml): the stack's own setting,
  # else config.env's, and the key from its file, on every call, whatever the
  # profiles, so no call renders the service differently and recreates it.
  for k in "${MAIL_SCREEN_SETTINGS[@]}"; do
    vars+=("$k=$(mail_screen_setting "$env_file" "$k")")
  done
  key=$(mail_screen_key) || exit 1
  # Like `env -i`: Compose gets only these variables, so the caller's shell
  # cannot override stack.env. Exported by the subshell, not passed as `env`'s
  # arguments, so the model key never shows in a command line.
  (
    while IFS= read -r k; do export -n "${k?}"; done < <(compgen -e)
    while read -r _ _ k; do export -nf "${k?}"; done < <(declare -Fx)
    export PATH HOME
    [[ -z ${DOCKER_HOST:-} ]] || export DOCKER_HOST
    for k in "${vars[@]}"; do export "${k?}"; done
    [[ -z $key ]] || export MAIL_SCREEN_API_KEY="$key"
    exec docker compose -p "lollo-$name" \
      --project-directory "$up/docker" \
      -f "$up/docker/compose.yml" \
      -f "$LOLLO_HOME/compose/hardening.yml" \
      -f "$LOLLO_HOME/compose/multi.yml" \
      -f "$LOLLO_HOME/compose/networks.yml" \
      -f "$LOLLO_HOME/compose/vault.yml" \
      -f "$LOLLO_HOME/compose/gmail-triggers.yml" \
      -f "$LOLLO_HOME/compose/news-radar.yml" \
      -f "$LOLLO_HOME/compose/mini-apps.yml" \
      -f "$LOLLO_HOME/compose/pipelock.yml" \
      -f "$LOLLO_HOME/compose/code-server.yml" \
      -f "$LOLLO_HOME/compose/outlook.yml" \
      -f "$LOLLO_HOME/compose/browser.yml" \
      -f "$LOLLO_HOME/compose/notifications.yml" \
      -f "$LOLLO_HOME/compose/mail-screen.yml" \
      -f "$LOLLO_HOME/compose/landing.yml" \
      -f "$LOLLO_HOME/compose/healthchecks.yml" \
      "${extra[@]}" \
      --env-file "$env_file" \
      "$@"
  )
}

# compose_shared ARGS... -> docker compose for the host's shared services
# (compose/shared/), one project for every stack. Its name has an underscore,
# which no stack name can, so it can never be a stack's project. No stack.env:
# an explicit empty env file keeps Compose from reading any .env.
compose_shared() {
  env -i PATH="$PATH" HOME="$HOME" ${DOCKER_HOST:+DOCKER_HOST="$DOCKER_HOST"} \
    docker compose -p lollo_shared \
    --project-directory "$LOLLO_HOME/compose/shared" \
    -f "$LOLLO_HOME/compose/shared/gotenberg.yml" \
    --env-file /dev/null \
    "$@"
}

# ── document tools ───────────────────────────────────────────────────────────
# doc_tools_tag -> the content hash of doc-tools/ (its tests, README.md, AGENTS.md
# and CLAUDE.md excluded), the tag of the tools' image and volume every stack
# with the lollo-doc-tools profile shares.
# Any change to what goes into the image is a new tag, so `up` rebuilds it,
# fills a new volume and recreates the app-servers; an unchanged tree reuses
# both. Ten hex characters.
doc_tools_tag() {
  local d=$LOLLO_HOME/doc-tools
  [[ -f $d/Dockerfile ]] || die "doc-tools/Dockerfile is missing"
  (cd "$d" && find . -type f ! -path './tests/*' ! -path ./README.md ! -path ./AGENTS.md ! -path ./CLAUDE.md ! -name '*.pyc' ! -path '*/__pycache__/*' -print0 |
    LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -c1-10)
}

doc_tools_image() { printf 'lollo-doc-tools:%s' "$(doc_tools_tag)"; }

# doc_tools_volume -> the volume the app-servers mount: the image's tools, copied
# out by lolloctl (ensure_doc_tools_volume). Not an image mount: Docker 29
# brings those back empty after a daemon restart.
doc_tools_volume() { printf 'lollo-doc-tools-%s' "$(doc_tools_tag)"; }

# doc_tools_network NAME -> the stack's internal network to the shared Gotenberg
doc_tools_network() { printf 'lollo-doc-tools-%s' "$1"; }

# DOC_TOOLS_LABEL marks the networks lolloctl made, with the stack's name.
DOC_TOOLS_LABEL=lollo.doc-tools.stack
# Where the app-server mounts the tools (compose/doc-tools.yml, the launchers and
# the MCP entries people add use it too), and where the image holds them.
DOC_TOOLS_TARGET=/opt/lollo-doc-tools

# host_docker ARGS... -> plain docker, under `env -i` like `compose`
host_docker() {
  env -i PATH="$PATH" HOME="$HOME" ${DOCKER_HOST:+DOCKER_HOST="$DOCKER_HOST"} docker "$@"
}

# stack_volume NAME VOLUME -> the Docker volume Compose names VOLUME in the stack
stack_volume() { printf 'lollo-%s_%s' "$1" "$2"; }

# has_volume NAME VOLUME -> success when the stack's VOLUME exists. Turning a
# profile off keeps its volume, and `compose down -v` deletes it either way.
has_volume() { host_docker volume inspect "$(stack_volume "$1" "$2")" >/dev/null 2>&1; }

# vault_volume NAME -> the Docker volume holding the stack's vault
vault_volume() { stack_volume "$1" vault-data; }
has_vault() { has_volume "$1" vault-data; }

# Whose receipts `receipts` reads: the agents' pipelock (pipelock-data) by
# default, the browser's (browser-pipelock-data) with --browser.
RECEIPTS_VOL=pipelock-data
# shellcheck disable=SC2034 # read by lolloctl's receipts_verify
RECEIPTS_SVC="lollo-pipelock"

# receipts_volume NAME -> the Docker volume holding the stack's pipelock receipts
# and their signing key
receipts_volume() { stack_volume "$1" "$RECEIPTS_VOL"; }
has_receipts() { has_volume "$1" "$RECEIPTS_VOL"; }
has_browser_receipts() { has_volume "$1" browser-pipelock-data; }

# news_radar_volume NAME -> the Docker volume holding the stack's monitors, sources and items
news_radar_volume() { stack_volume "$1" news-radar-data; }
has_news_radar() { has_volume "$1" news-radar-data; }
has_mini_apps() { has_volume "$1" mini-apps-data; }

# compose_label_mask CONFIG -> `--label KEY=` for each Compose label of an
# image's config (`image inspect`'s .Config, as JSON). A container inherits its
# image's labels, so Compose and `stale_services` would count a one-off
# container of a Compose-built image as one of the stack's; emptied, the labels
# no longer match the project filters.
compose_label_mask() {
  jq -r '.Labels // {} | keys[] | select(startswith("com.docker.compose.")) | "--label", "\(.)="' <<<"$1"
}

# stack_running NAME -> success when any of the stack's containers is running
stack_running() {
  local running
  running=$(compose "$1" ps --status running --services) || die "$1: docker compose ps failed"
  [[ -n $running ]]
}

# stack_live NAME -> success when any of the stack's containers has processes:
# running, paused (they resume where they were) or restarting
stack_live() {
  local live
  live=$(compose "$1" ps --status running --status paused --status restarting --services) || die "$1: docker compose ps failed"
  [[ -n $live ]]
}

# stale_services NAME -> services that have a container in the stack but are not
# enabled by its profiles: Compose leaves those running when a profile is dropped.
stale_services() {
  local enabled existing
  enabled=$(compose "$1" config --services) || die "$1: docker compose config failed"
  existing=$(host_docker ps -a --filter "label=com.docker.compose.project=lollo-$1" \
    --format '{{.Label "com.docker.compose.service"}}') || die "$1: docker ps failed"
  comm -23 <(sort -u <<<"$existing") <(sort -u <<<"$enabled") | sed '/^$/d'
}

# ── push notifications ───────────────────────────────────────────────────────
# vapid_keypair -> "<public> <private>", base64url as web-push expects: the
# uncompressed P-256 point (65 bytes) and the private scalar (32 bytes). The PEM
# stays in memory.
vapid_keypair() {
  local pem pub priv
  pem=$(openssl ecparam -name prime256v1 -genkey -noout) || die "openssl could not generate a VAPID key"
  pub=$(openssl ec -pubout -outform DER 2>/dev/null <<<"$pem" | tail -c 65 | base64url)
  priv=$(openssl ec -outform DER 2>/dev/null <<<"$pem" | tail -c +8 | head -c 32 | base64url)
  ((${#pub} == 87 && ${#priv} == 43)) || die "openssl produced a malformed VAPID key"
  printf '%s %s' "$pub" "$priv"
}

base64url() { base64 -w0 | tr '+/' '-_' | tr -d '='; }

# push_contact -> config.env's PUSH_CONTACT_EMAIL, the single address push
# services may write to about the stacks' notifications
push_contact() {
  local contact
  contact=$(cfg PUSH_CONTACT_EMAIL)
  [[ -n $contact ]] || die "PUSH_CONTACT_EMAIL is empty in config.env; set it to the operator's email address"
  contact=$(normalise_emails "$contact")
  [[ $contact != *,* ]] || die "PUSH_CONTACT_EMAIL in config.env must be a single address"
  printf '%s' "$contact"
}

# push_env_lines -> the stack.env lines of a new stack's push notifications from
# Lettuce's BFF: the contact address and the BFF's own VAPID keypair (PUSH_).
# The lollo's pair is the notifications service's (ensure_notify_secrets).
# Nothing makes them again: a new keypair would invalidate every browser
# subscription.
push_env_lines() {
  local contact push
  # Run inside $(...), where errexit is off: each failure ends it by hand.
  contact=$(push_contact) || exit 1
  push=$(vapid_keypair) || exit 1
  printf 'PUSH_VAPID_CONTACT_EMAIL=%s\nPUSH_VAPID_PUBLIC_KEY=%s\nPUSH_VAPID_PRIVATE_KEY=%s\n' \
    "$contact" "${push% *}" "${push#* }"
}

# sync_push_contact NAME -> the stack's PUSH_VAPID_CONTACT_EMAIL follows config.env
sync_push_contact() {
  local f contact
  f=$(stack_env "$1")
  contact=$(push_contact)
  [[ $(env_get "$f" PUSH_VAPID_CONTACT_EMAIL) == "$contact" ]] || env_set "$f" PUSH_VAPID_CONTACT_EMAIL "$contact"
}

# ensure_executor_token NAME -> gives the stack, once, the token the lollo
# executor presents to the /executor/v1/ APIs of landing and gmail-triggers.
# Nothing rotates it; to replace it, delete the line from stack.env and run
# `lolloctl up`.
ensure_executor_token() {
  local f
  f=$(stack_env "$1")
  [[ -n $(env_get "$f" LOLLO_EXECUTOR_TOKEN) ]] ||
    env_set "$f" LOLLO_EXECUTOR_TOKEN "$(openssl rand -hex 32)"
}

# ensure_outlook_secret NAME -> gives the stack, once, the key that seals the
# Outlook sidecar's stored session at rest. Kept only in stack.env (the sidecar's
# environment), never on the data volume. Nothing rotates it; replacing it makes
# the stored session unreadable, so the person signs in again on the page.
ensure_outlook_secret() {
  local f
  f=$(stack_env "$1")
  [[ -n $(env_get "$f" OUTLOOK_SECRET) ]] ||
    env_set "$f" OUTLOOK_SECRET "$(openssl rand -hex 32)"
}

# ensure_outlook_signin_secret NAME -> gives the stack, once, the secret only
# lollo-outlook and its sign-in browser know (OUTLOOK_SIGNIN_SECRET, the path of
# the browser's DevTools WebSocket), whatever the profiles. Made only when missing
# and never rotated by lolloctl; to replace it, delete its line from stack.env and
# run `lolloctl up`.
ensure_outlook_signin_secret() {
  local f secret
  f=$(stack_env "$1")
  if [[ -z $(env_get "$f" OUTLOOK_SIGNIN_SECRET) ]]; then
    secret=$(openssl rand 32 | base64url) || die "openssl could not generate the Outlook sign-in secret"
    [[ $secret =~ $BROWSER_SECRET_RE ]] || die "openssl produced a malformed Outlook sign-in secret"
    env_set "$f" OUTLOOK_SIGNIN_SECRET "$secret"
  fi
}

# NOTIFY_SOURCES: the senders of the notifications service, "<SOURCE> <service>":
# each has its own token, stack.env's NOTIFY_TOKEN_<SOURCE>, which only that
# Compose service and NOTIFY_SERVICE get.
NOTIFY_SOURCES=('VAULT lollo-vault' 'BROWSER lollo-browser' 'GMAIL_TRIGGERS lollo-gmail-triggers' 'NEWS_RADAR lollo-news-radar'
  'MINI_APPS lollo-mini-apps')
# The notifications service: the only one with the lollo's VAPID private key and
# every sender's token. Compose runs it whenever a sender's profile is on.
NOTIFY_SERVICE='lollo-notifications'

# notify_keypair_missing NAME -> success when the stack has no lollo VAPID
# keypair yet: ensure_notify_secrets would make it, the first time it runs there
notify_keypair_missing() {
  local f
  f=$(stack_env "$1")
  [[ -z $(env_get "$f" LOLLO_VAPID_PUBLIC_KEY) || -z $(env_get "$f" LOLLO_VAPID_PRIVATE_KEY) ]]
}

# notify_route_unrouted NAME -> success when the stack has a sender on whose
# token is still missing (a sender NOTIFY_SOURCES gained after the stack was
# made) and no sender on that already had its token: the tunnel then routes no
# /notifications/ yet. Runs before ensure_notify_secrets, so it holds once.
notify_route_unrouted() {
  local f profiles e new=0
  f=$(stack_env "$1")
  profiles=$(env_get "$f" COMPOSE_PROFILES)
  for e in "${NOTIFY_SOURCES[@]}"; do
    has_profile "$profiles" "${e#* }" || continue
    [[ -z $(env_get "$f" "NOTIFY_TOKEN_${e%% *}") ]] || return 1
    new=1
  done
  ((new))
}

# ensure_notify_secrets NAME -> gives the stack, once, what the notifications
# service needs: the lollo's VAPID keypair (LOLLO_VAPID_*, which only that
# service gets) and a token per sender (NOTIFY_TOKEN_<SOURCE>, which only it and
# that sender get), whatever the profiles, so a sender turned on later finds
# its token. Each is made only when missing; the values go into stack.env, never
# argv. The keypair is never rotated: a new one invalidates every device's
# subscription. A token may be replaced: delete its line and run `lolloctl up`.
ensure_notify_secrets() {
  local f pair e src
  f=$(stack_env "$1")
  if notify_keypair_missing "$1"; then
    pair=$(vapid_keypair) || exit 1
    env_set "$f" LOLLO_VAPID_PUBLIC_KEY "${pair% *}"
    env_set "$f" LOLLO_VAPID_PRIVATE_KEY "${pair#* }"
  fi
  for e in "${NOTIFY_SOURCES[@]}"; do
    src=${e%% *}
    [[ -n $(env_get "$f" "NOTIFY_TOKEN_$src") ]] ||
      env_set "$f" "NOTIFY_TOKEN_$src" "$(openssl rand -hex 32)"
  done
}

# SCREEN_SOURCES: the callers of the mail screen, "<SOURCE> <service>": each has
# its own token, stack.env's SCREEN_TOKEN_<SOURCE>, which only that Compose
# service and SCREEN_SERVICE get. compose/mail-screen.yml's profiles are the
# callers' (a test keeps the two in step).
SCREEN_SOURCES=('GMAIL_TRIGGERS lollo-gmail-triggers' 'OUTLOOK lollo-outlook')
# The mail screen: the only service with every caller's token and the model key.
# Compose runs it whenever a caller's profile is on.
SCREEN_SERVICE='lollo-mail-screen'
# The operator's model for the mail screen: config.env's for every stack, a
# stack.env's own for that stack (mail_screen_setting). compose_env passes them.
MAIL_SCREEN_SETTINGS=(MAIL_SCREEN_URL MAIL_SCREEN_MODEL MAIL_SCREEN_DAILY_CAP)

# ensure_screen_tokens NAME -> gives the stack, once, a token per caller of the
# mail screen (SCREEN_TOKEN_<SOURCE>, which only that service and the caller
# get), whatever the profiles, so a caller turned on later finds its own. Made
# only when missing, into stack.env, never argv, and never rotated by lolloctl;
# to replace one, delete its line and run `lolloctl up`.
ensure_screen_tokens() {
  local f e src
  f=$(stack_env "$1")
  for e in "${SCREEN_SOURCES[@]}"; do
    src=${e%% *}
    [[ -n $(env_get "$f" "SCREEN_TOKEN_$src") ]] ||
      env_set "$f" "SCREEN_TOKEN_$src" "$(openssl rand -hex 32)"
  done
}

# mail_screen_setting ENV_FILE KEY -> one of MAIL_SCREEN_SETTINGS: ENV_FILE's
# own value when it has one, else config.env's, maybe empty
mail_screen_setting() {
  local v
  v=$(env_get "$1" "$2")
  [[ -n $v ]] || v=$(cfg "$2")
  printf '%s' "$v"
}

# mail_screen_key -> the mail screen's model key, from mail_screen_key_file,
# without its trailing newline; nothing when the file is missing or empty (a
# model server without a key). Dies when the file is readable by others or is
# not one line of printable characters. compose_env exports it as
# MAIL_SCREEN_API_KEY to Compose, never in argv or stack.env; only
# compose/mail-screen.yml uses it.
mail_screen_key() {
  local f key
  f=$(mail_screen_key_file)
  [[ -f $f ]] || return 0
  [[ $(file_mode "$f") == 600 ]] || die "the mail screen's key file must be mode 600 (chmod 600 $f)"
  key=$(<"$f")
  key=${key%$'\r'}
  [[ $key =~ ^[[:graph:]]*$ ]] || die "$f must hold the key alone, on one line, without spaces"
  printf '%s' "$key"
}

# BROWSER_SECRET_RE: the engine's secret, base64url. It is the path of the
# engine's control WebSocket, and its first 8 characters the display's password.
BROWSER_SECRET_RE='^[A-Za-z0-9_-]{43,}$'

# ensure_browser_secrets NAME -> gives the stack, once, the secret only the
# engine and lollo-browser know (BROWSER_ENGINE_SECRET), whatever the profiles,
# so a stack that turns the browser on later has it. Made only when missing and
# never rotated by lolloctl; to replace it, delete its line from stack.env and
# run `lolloctl up`. The browser's notifications go through the notifications
# service (ensure_notify_secrets).
ensure_browser_secrets() {
  local f secret
  f=$(stack_env "$1")
  if [[ -z $(env_get "$f" BROWSER_ENGINE_SECRET) ]]; then
    secret=$(openssl rand 32 | base64url) || die "openssl could not generate the browser's engine secret"
    [[ $secret =~ $BROWSER_SECRET_RE ]] || die "openssl produced a malformed browser engine secret"
    env_set "$f" BROWSER_ENGINE_SECRET "$secret"
  fi
}

# env_without_profile FILE PROFILE -> the path of a private temp copy of the env
# FILE whose COMPOSE_PROFILES lacks PROFILE; the caller removes it
env_without_profile() {
  local tmp list p out=()
  tmp=$(mktemp "$1.XXXXXX")
  chmod 600 "$tmp"
  list=$(env_get "$1" COMPOSE_PROFILES)
  local IFS=,
  for p in $list; do
    [[ $p == "$2" ]] || out+=("$p")
  done
  { grep -v '^COMPOSE_PROFILES=' "$1" || true; printf 'COMPOSE_PROFILES=%s\n' "${out[*]}"; } >"$tmp"
  printf '%s' "$tmp"
}

# The admin's News Radar settings: config.env keys that `up` copies into each
# stack.env (compose/news-radar.yml reads them from there); an empty or missing
# key leaves the service's default.
NEWS_RADAR_SETTINGS=(NEWS_RADAR_DEFAULT_TIMES NEWS_RADAR_MAX_REPORTS_PER_DAY NEWS_RADAR_MIN_INTERVAL NEWS_RADAR_MAX_SOURCES NEWS_RADAR_MAX_MONITORS)

# sync_news_radar_settings NAME -> each NEWS_RADAR_SETTINGS key of config.env in the
# stack's stack.env, and none that config.env lacks
sync_news_radar_settings() {
  local f k v
  f=$(stack_env "$1")
  for k in "${NEWS_RADAR_SETTINGS[@]}"; do
    v=$(cfg "$k")
    if [[ -n $v ]]; then
      [[ $(env_get "$f" "$k") == "$v" ]] || env_set "$f" "$k" "$v"
    elif env_has "$f" "$k"; then
      env_unset "$f" "$k"
    fi
  done
}

# sync_lollo_profiles NAME -> LOLLO_PROFILES, the lollo pages the landing page
# links to (Mini Apps' owner pages, /mini-apps/, among them), follows
# COMPOSE_PROFILES. Only the landing service gets it (not the vault, which a
# recreate would relock), so another profile changes nothing in its config.
# LOLLO_APPS_ORIGIN, from a build that linked the apps host instead, goes.
sync_lollo_profiles() {
  local f lollo
  f=$(stack_env "$1")
  lollo=$(lollo_profiles "$(env_get "$f" COMPOSE_PROFILES)")
  [[ $(env_get "$f" LOLLO_PROFILES) == "$lollo" ]] || env_set "$f" LOLLO_PROFILES "$lollo"
  ! env_has "$f" LOLLO_APPS_ORIGIN || env_unset "$f" LOLLO_APPS_ORIGIN
}

# The config check_stack last rendered from a stack's own stack.env, and its name.
CHECKED_NAME="" CHECKED_CONFIG=""

# check_stack NAME [--profiles LIST] -> dies with the first reason the stack must
# not start. With --profiles, `profiles` checks the stack as it will be under
# LIST, before it writes the lists: the stack.env and config.env lists may differ
# then, and the config is rendered from a copy of stack.env with LIST in it.
check_stack() {
  local name=$1 f k p profiles rendered published updating sniffing tmp
  f=$(stack_env "$name")
  [[ -f $f ]] || die "$name: stack.env missing"
  [[ $(file_mode "$f") == 600 ]] || die "$name: stack.env must be mode 600"
  if grep -q '^DEV_BYPASS_' "$f"; then
    die "$name: DEV_BYPASS_* is set; it would bypass Cloudflare Access entirely"
  fi
  for k in SESSION_SECRET LETTA_STATE_DIR PUBLIC_ORIGIN ALLOWED_USERS COMPOSE_PROFILES \
    CF_ACCESS_TEAM_DOMAIN CF_ACCESS_AUD CLOUDFLARE_TUNNEL_TOKEN \
    PUSH_VAPID_PUBLIC_KEY PUSH_VAPID_PRIVATE_KEY PUSH_VAPID_CONTACT_EMAIL; do
    [[ -n $(env_get "$f" "$k") ]] || die "$name: $k is empty"
  done
  # Made by up (ensure_notify_secrets), so a stack from before them passes once it ran.
  for k in LOLLO_VAPID_PUBLIC_KEY LOLLO_VAPID_PRIVATE_KEY; do
    [[ -n $(env_get "$f" "$k") ]] || die "$name: $k is empty (run: lolloctl up $name, which makes it once)"
  done
  k=$(env_get "$f" SESSION_SECRET)
  ((${#k} >= 32)) || die "$name: SESSION_SECRET is shorter than 32 characters"
  if [[ ${2:-} == --profiles ]]; then
    profiles=$3
  else
    profiles=$(env_get "$f" COMPOSE_PROFILES)
    has_profile "$profiles" cloudflared || die "$name: COMPOSE_PROFILES must contain cloudflared"
    # stack.env holds the copy Compose reads of the list stacks.conf (or, for a
    # stack without its own list, config.env) says; a hand edit of either
    # starts nothing until profiles or apply has checked and written it.
    p=$(stack_profiles "$name") || exit 1
    [[ $profiles == "$p" ]] ||
      die "$name: COMPOSE_PROFILES ($profiles) differs from its list ($p, $(profiles_source "$name")); bring it in step with: $(profiles_command "$name" "$p") (or lolloctl apply)"
  fi
  k=$(missing_required "$profiles")
  [[ -z $k ]] ||
    die "$name: its profiles lack $k, which REQUIRED_PROFILES in config.env requires; set its list with: $(profiles_command "$name" "<list>")"
  k=$(profile_unmet "$profiles")
  [[ -z $k ]] || die "$name: $k"
  CHECKED_NAME=""
  if [[ $profiles == "$(env_get "$f" COMPOSE_PROFILES)" ]]; then
    rendered=$(compose "$name" config --format json) || die "$name: docker compose config failed"
    # Kept for up_stack's build_local_images: the stack as stack.env renders it.
    # A check that refuses it dies, so a kept config is always one that passed.
    # shellcheck disable=SC2034 # read by lolloctl's build_local_images
    CHECKED_NAME=$name CHECKED_CONFIG=$rendered
  else
    tmp=$(mktemp "$f.XXXXXX")
    chmod 600 "$tmp"
    { grep -v '^COMPOSE_PROFILES=' "$f" || true; printf 'COMPOSE_PROFILES=%s\n' "$profiles"; } >"$tmp"
    rendered=$(compose_env "$tmp" "$name" config --format json) || {
      rm -f "$tmp"
      die "$name: docker compose config failed"
    }
    rm -f "$tmp"
  fi
  published=$(jq '[.services[] | (.ports // []) | length] | add // 0' <<<"$rendered")
  [[ $published == 0 ]] || die "$name: $published published port(s) in the rendered config; nothing may be published"
  updating=$(jq -r '[.services | to_entries[]
    | select(.key == "app-server" or .key == "channel-gateway")
    | select(.value.environment.DISABLE_AUTOUPDATER != "1") | .key] | join(", ")' <<<"$rendered")
  [[ -z $updating ]] ||
    die "$name: DISABLE_AUTOUPDATER is not 1 for $updating; letta-code would reinstall itself over the pinned version (compose/hardening.yml)"
  # The app-server's namespace (agents are root there), and the upstream helpers on
  # the stack network, where Access JWTs, the vault passphrase and redeemed values
  # travel in plain HTTP. A service whose profile is off is not rendered.
  sniffing=$(jq -r '[.services | to_entries[]
    | select(.key == "app-server" or .value.network_mode == "service:app-server"
      or (.key | IN("cloudflared", "searxng", "ddg-mcp", "google-mcp")))
    | select((.value.cap_drop // []) | (index("NET_RAW") or index("ALL")) | not) | .key] | join(", ")' <<<"$rendered")
  [[ -z $sniffing ]] ||
    die "$name: $sniffing must drop NET_RAW; with it a container could capture the plain HTTP on the stack network, Access JWTs included (compose/hardening.yml)"
  k=$(volume_users "$rendered" google-creds bff google-mcp lollo-gmail-triggers)
  [[ -z $k ]] || die "$name: $k mount(s) google-creds (the Google token); only bff, google-mcp and lollo-gmail-triggers may"
  # volumes_from would hand another service every mount of the one it names.
  k=$(jq -r '([.services | to_entries[]
      | select([(.value.volumes // [])[] | select(.source == "google-creds" or .source == "vault-data"
        or .source == "pipelock-data" or .source == "browser-pipelock-data" or .source == "code-server-data" or .source == "code-exec-keys"
        or .source == "code-server-sock" or .source == "news-radar-data" or .source == "outlook-data" or .source == "browser-data"
        or .source == "notifications-data" or .source == "mini-apps-data")] | length > 0)
      | .key] + ["lollo-gmail-triggers", "lollo-vault", "lollo-pipelock", "lollo-browser-pipelock", "lollo-news-radar", "lollo-outlook", "lollo-code-server", "lollo-code-server-editor", "lollo-code-server-exec", "lollo-browser", "lollo-notifications", "lollo-mini-apps"]) as $held
    | [.services | to_entries[] | .key as $k | (.value.volumes_from // [])[]
      | sub("^service:"; "") | sub(":(ro|rw)$"; "") | select(. as $t | $held | index($t)) | "\($k) from \(.)"]
    | join(", ")' <<<"$rendered")
  [[ -z $k ]] || die "$name: volumes_from reaches the Google token, the vault, the gmail-triggers rules, the pipelock receipts, News Radar, the Outlook session, Mini Apps, the browser's data, the notification subscriptions or the code editor ($k)"
  # Both volumes outlive their profile, so these hold whatever the profiles.
  k=$(volume_users "$rendered" vault-data lollo-vault)
  [[ -z $k ]] || die "$name: $k mount(s) the vault's volume; only the vault service may"
  k=$(volume_users "$rendered" pipelock-data lollo-pipelock)
  [[ -z $k ]] || die "$name: $k mount(s) pipelock's volume (its signing key and receipts); only lollo-pipelock may"
  k=$(volume_users "$rendered" browser-pipelock-data lollo-browser-pipelock)
  [[ -z $k ]] || die "$name: $k mount(s) the browser's pipelock's volume (its signing key and receipts); only lollo-browser-pipelock may"
  k=$(volume_users "$rendered" news-radar-data lollo-news-radar)
  [[ -z $k ]] || die "$name: $k mount(s) News Radar's volume; only lollo-news-radar may"
  k=$(volume_users "$rendered" outlook-data lollo-outlook)
  [[ -z $k ]] || die "$name: $k mount(s) the Outlook session volume (the bearer token); only lollo-outlook may"
  k=$(volume_users "$rendered" mini-apps-data lollo-mini-apps)
  [[ -z $k ]] || die "$name: $k mount(s) Mini Apps' volume (every app's data); only lollo-mini-apps may"
  k=$(volume_users "$rendered" browser-data lollo-browser)
  [[ -z $k ]] || die "$name: $k mount(s) the browser's volume (its kept sign-ins, settings and audit log); only lollo-browser may"
  k=$(volume_users "$rendered" notifications-data "$NOTIFY_SERVICE")
  [[ -z $k ]] || die "$name: $k mount(s) the notifications service's volume (every device's subscription); only $NOTIFY_SERVICE may"
  k=$(volume_users "$rendered" code-server-data lollo-code-server-editor)
  [[ -z $k ]] || die "$name: $k mount(s) the code editor's volume (its state and SSH key); only lollo-code-server-editor may"
  k=$(volume_users "$rendered" code-exec-keys lollo-code-server-editor lollo-code-server-exec)
  [[ -z $k ]] || die "$name: $k mount(s) the code editor's SSH keys; only lollo-code-server-editor and lollo-code-server-exec may"
  k=$(volume_users "$rendered" code-server-sock lollo-code-server lollo-code-server-editor)
  [[ -z $k ]] || die "$name: $k mount(s) the code editor's socket; only lollo-code-server and lollo-code-server-editor may"
  # A shared network namespace would reach the editor's socket-less ports and the shell's sshd.
  k=$(jq -r '[.services | to_entries[] | (.value.network_mode // "") as $m
      | select($m | test("^service:lollo-code-server(-editor|-exec)?$") or (startswith("container:") and contains("code-server")))
      | "\(.key) shares the network namespace of the code editor (\($m))"] | join("; ")' <<<"$rendered")
  [[ -z $k ]] || die "$name: $k"
  # The browser's engine loads hostile pages; its network leads only to the
  # browser's own pipelock. Sharing its namespace, or lollo-pipelock's (the
  # agents' only way out, which may reach the operator's private destinations),
  # would put a service on that network, or beside those destinations.
  k=$(jq -r '[.services | to_entries[] | (.value.network_mode // "") as $m
      | select($m | test("^service:lollo-browser(-engine)?$") or (startswith("container:") and contains("lollo-browser")))
      | "\(.key) shares the network namespace of the browser (\($m))"] | join("; ")' <<<"$rendered")
  [[ -z $k ]] || die "$name: $k"
  k=$(jq -r '[.services | to_entries[] | (.value.network_mode // "") as $m
      | select($m | test("^service:lollo-(browser-)?pipelock$") or (startswith("container:") and contains("pipelock")))
      | "\(.key) shares the network namespace of a pipelock (\($m))"] | join("; ")' <<<"$rendered")
  [[ -z $k ]] || die "$name: $k"
  k=$(browser_network_members "$name" "$rendered" | awk '!/^lollo-browser(-engine|-pipelock)?$/' | paste -sd, - | sed 's/,/, /g')
  [[ -z $k ]] || die "$name: $k join(s) the browser's network; only lollo-browser-engine, lollo-browser and lollo-browser-pipelock may (compose/browser.yml)"
  # Outlook's sign-in browser runs Microsoft's pages with the person's password
  # typed in, and its network leads only to lollo-outlook's proxy; lollo-outlook
  # holds the mail token. Sharing either namespace, or joining that network,
  # would reach them.
  k=$(jq -r '[.services | to_entries[] | (.value.network_mode // "") as $m
      | select($m | test("^service:lollo-outlook(-signin)?$") or (startswith("container:") and contains("lollo-outlook")))
      | "\(.key) shares the network namespace of Outlook (\($m))"] | join("; ")' <<<"$rendered")
  [[ -z $k ]] || die "$name: $k"
  k=$(outlook_signin_members "$name" "$rendered" | awk '!/^lollo-outlook(-signin)?$/' | paste -sd, - | sed 's/,/, /g')
  [[ -z $k ]] || die "$name: $k join(s) Outlook's sign-in network; only lollo-outlook and lollo-outlook-signin may (compose/outlook.yml)"
  check_images "$name" "$rendered"
  # Whatever the profiles: the tokens are made either way, and a sender turned
  # on later must find its own the only one it holds.
  check_notify_secrets "$name" "$rendered" "$f"
  check_screen_secrets "$name" "$rendered" "$f"
  if has_profile "$profiles" lollo-vault; then
    check_sidecar "$name" "$rendered" lollo-vault lollo-vault compose/vault.yml
  fi
  if has_profile "$profiles" lollo-pipelock; then
    check_pipelock "$name" "$rendered" "$profiles"
  fi
  if has_profile "$profiles" lollo-code-server; then
    check_code_server "$name" "$rendered" "$(env_get "$f" LETTA_STATE_DIR)"
  fi
  if has_profile "$profiles" lollo-gmail-triggers; then
    check_gmail_triggers "$name" "$rendered" "$(env_get "$f" LETTA_STATE_DIR)"
  fi
  if has_profile "$profiles" lollo-news-radar; then
    check_news_radar "$name" "$rendered"
  fi
  if has_profile "$profiles" lollo-outlook; then
    check_outlook "$name" "$rendered" "$f"
  fi
  if has_profile "$profiles" lollo-mini-apps; then
    check_mini_apps "$name" "$rendered" "$f"
  fi
  if has_profile "$profiles" lollo-browser; then
    [[ $(env_get "$f" BROWSER_ENGINE_SECRET) =~ $BROWSER_SECRET_RE ]] ||
      die "$name: BROWSER_ENGINE_SECRET must be at least 43 base64url characters (delete the line and run: lolloctl up $name)"
    check_browser "$name" "$rendered"
  fi
  k=$(notify_profiles "$profiles")
  if [[ -n $k ]]; then
    check_notifications "$name" "$rendered" "${k%%,*}"
  fi
  k=$(screen_profiles "$profiles")
  if [[ -n $k ]]; then
    check_mail_screen "$name" "$rendered" "${k%%,*}" "$f"
  fi
  k=$(lollo_profiles "$profiles")
  if [[ -n $k ]]; then
    for p in LOLLO_ORIGIN CF_LOLLO_AUD; do
      [[ -n $(env_get "$f" "$p") ]] || die "$name: $p is empty"
    done
    [[ $(env_get "$f" LOLLO_EXECUTOR_TOKEN) =~ ^[0-9a-f]{64}$ ]] ||
      die "$name: LOLLO_EXECUTOR_TOKEN must be 64 lowercase hex characters (delete the line and run: lolloctl up $name)"
    check_landing "$name" "$rendered" "${k%%,*}"
  fi
  check_lollo_audience "$name" "$rendered" "$f"
  # Whatever the profiles: the tools' volume (by key or by name) and image mounts
  # are the app-server's only.
  k=$(jq -r '[.volumes // {} | to_entries[] | select((.value.name // "") | startswith("lollo-doc-tools")) | .key] as $tools
    | [.services | to_entries[] | select(.key != "app-server")
    | select([(.value.volumes // [])[] | select(.type == "image" or ((.source // "") as $s
        | $s == "doc-tools" or ($s | startswith("lollo-doc-tools")) or ($tools | index($s))))] | length > 0)
    | .key] | join(", ")' <<<"$rendered")
  [[ -z $k ]] || die "$name: $k mount(s) an image or the document tools; only the app-server may (compose/doc-tools.yml)"
  if has_profile "$profiles" lollo-doc-tools; then
    check_doc_tools "$name" "$rendered" "$profiles"
  fi
}

# check_doc_tools NAME RENDERED PROFILES -> the app-server keeps what
# compose/doc-tools.yml gives it and nothing more: the tools' volume of this
# tree, read-only, at /opt/lollo-doc-tools; the stack's internal network to
# Gotenberg, which no other service joins, beside its default network, or,
# with lollo-pipelock, beside the internal ones only (check_pipelock holds
# those).
check_doc_tools() {
  local name=$1 rendered=$2 profiles=$3 vol net k
  vol=$(doc_tools_volume)
  net=$(doc_tools_network "$name")
  jq -e --arg t "$DOC_TOOLS_TARGET" '[.services["app-server"].volumes // [] | .[] | select(.target == $t)]
    | length == 1 and .[0].type == "volume" and .[0].source == "doc-tools" and .[0].read_only == true' <<<"$rendered" >/dev/null ||
    die "$name: the app-server must mount the volume $vol read-only at /opt/lollo-doc-tools, and nothing else there (compose/doc-tools.yml)"
  jq -e --arg v "$vol" '.volumes["doc-tools"] | .external == true and .name == $v' <<<"$rendered" >/dev/null ||
    die "$name: the doc-tools volume must be the external $vol (compose/doc-tools.yml)"
  jq -e '.services["app-server"].networks // {} | has("doc-tools")' <<<"$rendered" >/dev/null ||
    die "$name: the app-server must be on the doc-tools network (compose/doc-tools.yml)"
  if ! has_profile "$profiles" lollo-pipelock; then
    jq -e '.services["app-server"].networks // {} | has("default")' <<<"$rendered" >/dev/null ||
      die "$name: the app-server must be on its default network beside doc-tools; without default it loses the rest of the stack (compose/doc-tools.yml)"
  fi
  k=$(jq -r '[.services | to_entries[] | select(.key != "app-server") | select(.value.networks // {} | has("doc-tools")) | .key] | join(", ")' <<<"$rendered")
  [[ -z $k ]] || die "$name: $k join(s) the doc-tools network; only the app-server may (compose/doc-tools.yml)"
  jq -e --arg n "$net" '.networks["doc-tools"] | .external == true and .name == $n' <<<"$rendered" >/dev/null ||
    die "$name: the doc-tools network must be the external $net (compose/doc-tools.yml)"
  if host_docker network inspect "$net" >/dev/null 2>&1; then
    k=$(host_docker network inspect "$net" --format "{{.Internal}} {{index .Labels \"$DOC_TOOLS_LABEL\"}}")
    [[ $k == "true $name" ]] ||
      die "$name: $net must be an internal network lolloctl made for $name; remove it (docker network rm $net) and run: lolloctl up $name"
  fi
}


# check_gotenberg RENDERED -> the shared Gotenberg (compose/shared/gotenberg.yml,
# rendered) keeps its hardening (a non-root user and no-new-privileges too),
# publishes nothing, mounts nothing but tmpfs, joins only internal networks,
# and keeps the flags that stop a document from fetching URLs, none of them
# turned back off by a later --flag=false
check_gotenberg() {
  local rendered=$1 svc flag
  svc=$(jq -c '.services.gotenberg // empty' <<<"$rendered")
  [[ -n $svc ]] || die "the shared gotenberg service is missing (compose/shared/gotenberg.yml)"
  check_hardened shared gotenberg "$svc"
  jq -e '((.user // "") | . != "" and (test("^(0|root)(:|$)") | not))
    and ((.security_opt // []) | any(. == "no-new-privileges:true" or . == "no-new-privileges"))' <<<"$svc" >/dev/null ||
    die "shared: gotenberg must run as a non-root user with no-new-privileges (compose/shared/gotenberg.yml)"
  jq -e '(.ports // []) | length == 0' <<<"$svc" >/dev/null || die "shared: gotenberg must not publish ports"
  jq -e '(.volumes // []) | length == 0' <<<"$svc" >/dev/null || die "shared: gotenberg must not mount anything (tmpfs only)"
  jq -e '[.networks // {} | to_entries[] | select(.value.internal != true)] | length == 0' <<<"$rendered" >/dev/null ||
    die "shared: gotenberg's own network must be internal"
  for flag in --chromium-deny-private-ips --chromium-deny-public-ips --chromium-disable-javascript \
    --libreoffice-deny-private-ips --libreoffice-deny-public-ips --api-disable-download-from --webhook-disable; do
    jq -e --arg f "$flag" '(.command // []) | index($f) and all(.[]; (startswith($f + "=") | not) or . == $f + "=true")' <<<"$svc" >/dev/null ||
      die "shared: gotenberg must run with $flag; without it a document can fetch URLs inside the host (compose/shared/gotenberg.yml)"
  done
  jq -e '[(.command // [])[] | select(test("allow-list|disable-web-security|log-level=debug"))] | length == 0' <<<"$svc" >/dev/null ||
    die "shared: gotenberg must not set an allow-list, disable web security or log at debug (compose/shared/gotenberg.yml)"
}

# paths_overlap A B -> success when A and B are the same path or one contains
# the other ("/" contains every path)
paths_overlap() {
  local a=${1%/} b=${2%/}
  [[ -z $a || -z $b || $a == "$b" || $a == "$b"/* || $b == "$a"/* ]]
}

# reaches PATH TARGET -> success when PATH, as written or with its symlinks
# resolved, overlaps TARGET
reaches() {
  paths_overlap "$1" "$2" || paths_overlap "$(realpath -m -- "$1")" "$(realpath -m -- "$2")"
}

# volume_users RENDERED VOLUME SERVICE... -> the services, other than these, that
# mount the named volume VOLUME, comma-separated
volume_users() {
  local rendered=$1 volume=$2
  shift 2
  jq -r --arg v "$volume" '[.services | to_entries[] | select(.key as $k | $ARGS.positional | index($k) | not)
    | select([(.value.volumes // [])[] | select(.source == $v)] | length > 0) | .key] | join(", ")' --args "$@" <<<"$rendered"
}

# check_images NAME RENDERED -> the images the stack runs are the ones
# lolloctl means: in release mode, each published lollo service runs the name
# RELEASE gives it (a hand edit cannot swap one in); and the shell's base is the
# app-server's image as the render names it (app_server_image follows upstream's
# naming, an upstream seam)
check_images() {
  local name=$1 rendered=$2 img svc svcs want got
  if release_mode; then
    while read -r img _ _ svcs; do
      [[ $svcs != - ]] || continue
      want=$(image_name "$img")
      # One image can run as several services (the two pipelocks).
      for svc in ${svcs//,/ }; do
        got=$(jq -r --arg s "$svc" '.services[$s].image // empty' <<<"$rendered")
        [[ -z $got ]] && continue
        [[ $got == "$want" ]] || die "$name: $svc runs $got, not the release's $want"
      done
    done < <(published_images)
  fi
  if jq -e '.services["lollo-code-server-exec"]' <<<"$rendered" >/dev/null; then
    want=$(app_server_image)
    got=$(jq -r '.services["app-server"].image // empty' <<<"$rendered")
    [[ $got == "$want" ]] ||
      die "$name: the app-server's image is $got, but the code editor's shell would build FROM $want; upstream's image naming changed (app_server_image)"
  fi
}

# check_hardened NAME SERVICE SVC -> the sidecar SERVICE (rendered as the JSON
# SVC) keeps what its overlay gives it: a read-only root filesystem, no
# capabilities, and what check_isolated checks
check_hardened() {
  local name=$1 s=$2 svc=$3
  jq -e '.read_only == true' <<<"$svc" >/dev/null || die "$name: $s must have read_only: true"
  jq -e '(.cap_drop // []) | index("ALL")' <<<"$svc" >/dev/null || die "$name: $s must drop all capabilities (cap_drop: [ALL])"
  check_isolated "$name" "$s" "$svc"
}

# check_isolated NAME SERVICE SVC -> SERVICE gains no capability or privilege,
# keeps its own namespaces, borrows no mounts and has no devices
check_isolated() {
  local name=$1 s=$2 svc=$3 k
  k=$(jq -r '[(select(.privileged == true) | "privileged"), (select((.cap_add // []) | length > 0) | "cap_add"),
    (select(.network_mode != null) | "network_mode"), (select(.pid != null) | "pid"), (select(.ipc != null) | "ipc"),
    (select((.volumes_from // []) | length > 0) | "volumes_from"), (select((.devices // []) | length > 0) | "devices")]
    | join(", ")' <<<"$svc")
  [[ -z $k ]] || die "$name: $s must not set $k"
}

# check_sidecar NAME RENDERED PROFILE SERVICE OVERLAY -> the sidecar SERVICE,
# whose PROFILE is on, keeps the isolation OVERLAY gives it: it is rendered,
# hardened (check_hardened) and has no host paths
check_sidecar() {
  local name=$1 profile=$3 s=$4 overlay=$5 svc
  svc=$(jq -c --arg s "$s" '.services[$s] // empty' <<<"$2")
  [[ -n $svc ]] || die "$name: the $profile profile is on but $s is not in the rendered config ($overlay)"
  check_hardened "$name" "$s" "$svc"
  jq -e '[(.volumes // [])[] | select(.type != "volume" and .type != "tmpfs")] | length == 0' <<<"$svc" >/dev/null ||
    die "$name: $s must not mount host paths"
}

# The services agents, the BFF and the lollo executor call inside the stack,
# which compose/networks.yml puts on the internal `agents` network beside the
# app-server; with lollo-pipelock the agents' pipelock joins them.
AGENTS_NETWORK_MEMBERS=" app-server lollo-pipelock lollo-vault lollo-gmail-triggers lollo-news-radar lollo-outlook lollo-browser lollo-mini-apps landing searxng ddg-mcp google-mcp "
# The SSH drop-in compose/pipelock-proxy.yml copies into the app-server and the
# BFF: every SSH connection through a CONNECT tunnel to lollo-pipelock.
SSH_DROPIN_TARGET=/etc/ssh/ssh_config.d/lollo-egress.conf
SSH_DROPIN_LINES=$'Host *\n  ProxyCommand nc -X connect -x lollo-pipelock:8888 %h %p'

# check_pipelock NAME RENDERED PROFILES -> with lollo-pipelock, pipelock is the
# only way out of the app-server's network namespace
# (agents-leave-only-through-pipelock, compose/pipelock-proxy.yml):
# - lollo-pipelock keeps what compose/pipelock.yml gives it (check_sidecar),
#   PIPELOCK_ROLE=agents, and the `agents` and `default` networks only;
# - the app-server is on `agents` and `lettuce-ingress` only (plus the
#   doc-tools network with that profile), both internal, so the namespace has
#   no route out but pipelock; `lettuce-ingress` holds only cloudflared and the
#   app-server, `agents` only AGENTS_NETWORK_MEMBERS;
# - the app-server, the BFF and channel-gateway (when rendered) have the proxy
#   variables, the BFF and channel-gateway the app-server's very values, and
#   `NO_PROXY` keeps the services that must never pass pipelock: the vault's
#   values, the executor's token (gmail-triggers, news-radar, landing),
#   Outlook's mail (lollo-outlook), the vault values agents type through the
#   browser (lollo-browser);
# - the app-server and the BFF carry the SSH drop-in, routing to pipelock.
check_pipelock() {
  local name=$1 rendered=$2 profiles=${3:-} k v s want got
  check_sidecar "$name" "$rendered" lollo-pipelock lollo-pipelock compose/pipelock.yml
  jq -e '.services["lollo-pipelock"].environment.PIPELOCK_ROLE == "agents"' <<<"$rendered" >/dev/null ||
    die "$name: lollo-pipelock must run with PIPELOCK_ROLE=agents (compose/pipelock.yml)"
  # The BFF leaves through it and fetches the Access team domain's keys to
  # check every Lettuce sign-in: the browser's deny list would break sign-in.
  jq -e '.services["lollo-pipelock"].environment | has("LOLLO_DENY_HOSTS") | not' <<<"$rendered" >/dev/null ||
    die "$name: lollo-pipelock must not get LOLLO_DENY_HOSTS: the BFF checks every Lettuce sign-in against the Access team domain through it (compose/pipelock.yml)"
  jq -e '(.services["lollo-pipelock"].networks // {} | keys) == ["agents", "default"]' <<<"$rendered" >/dev/null ||
    die "$name: lollo-pipelock must be on the agents and default networks only: the agents' way out, never on the browser's network (compose/pipelock.yml)"
  want='["agents","lettuce-ingress"]'
  has_profile "$profiles" lollo-doc-tools && want='["agents","doc-tools","lettuce-ingress"]'
  got=$(jq -c '.services["app-server"].networks // {"default": null} | keys' <<<"$rendered")
  [[ $got == "$want" ]] ||
    die "$name: the app-server must be on the internal networks $want only, so its only way out is pipelock (found: $got; compose/pipelock-proxy.yml)"
  for k in agents lettuce-ingress; do
    jq -e --arg k "$k" '.networks[$k].internal == true' <<<"$rendered" >/dev/null ||
      die "$name: the $k network must be internal, or the app-server's namespace has a way out around pipelock (compose/networks.yml)"
  done
  k=$(jq -r '[.services | to_entries[] | select(.value.networks // {} | has("lettuce-ingress")) | .key
    | select(. != "app-server" and . != "cloudflared")] | join(", ")' <<<"$rendered")
  [[ -z $k ]] || die "$name: $k join(s) lettuce-ingress; only cloudflared and the app-server may (compose/networks.yml)"
  k=$(jq -r --arg m "$AGENTS_NETWORK_MEMBERS" '[.services | to_entries[] | select(.value.networks // {} | has("agents")) | .key
    | select(. as $s | $m | contains(" " + $s + " ") | not)] | join(", ")' <<<"$rendered")
  [[ -z $k ]] || die "$name: $k join(s) the agents network; only the services agents call and lollo-pipelock may (compose/networks.yml)"
  for k in HTTPS_PROXY https_proxy HTTP_PROXY http_proxy; do
    v=$(jq -r --arg k "$k" '.services["app-server"].environment[$k] // ""' <<<"$rendered")
    [[ $v == http://lollo-pipelock:8888 ]] ||
      die "$name: the app-server's $k must be http://lollo-pipelock:8888 with the lollo-pipelock profile (compose/pipelock-proxy.yml)"
  done
  for k in NO_PROXY no_proxy; do
    for v in lollo-vault lollo-gmail-triggers lollo-news-radar lollo-outlook lollo-browser landing; do
      jq -e --arg k "$k" --arg v "$v" '.services["app-server"].environment[$k] // "" | split(",") | index($v)' <<<"$rendered" >/dev/null ||
        die "$name: the app-server's $k must list $v; pipelock must not see its traffic (compose/pipelock-proxy.yml)"
    done
  done
  # The BFF and channel-gateway share the namespace: their own calls (Google,
  # push services, Telegram) go through pipelock with the same settings.
  for s in bff channel-gateway; do
    jq -e --arg s "$s" '.services[$s]' <<<"$rendered" >/dev/null || continue
    for k in HTTPS_PROXY https_proxy HTTP_PROXY http_proxy NO_PROXY no_proxy; do
      jq -e --arg s "$s" --arg k "$k" '.services[$s].environment[$k] == .services["app-server"].environment[$k]' <<<"$rendered" >/dev/null ||
        die "$name: $s's $k must be the app-server's; it shares its network namespace, whose only way out is pipelock (compose/pipelock-proxy.yml)"
    done
  done
  for s in app-server bff; do
    got=$(jq -r --arg s "$s" --arg t "$SSH_DROPIN_TARGET" '
      [.services[$s].configs // [] | .[] | select(.target == $t) | .source] as $src
      | if ($src | length) == 1 then (.configs[$src[0]].content // "") else "" end' <<<"$rendered" |
      grep -v '^[[:space:]]*\(#\|$\)' || true)
    [[ $got == "$SSH_DROPIN_LINES" ]] ||
      die "$name: $s must carry the SSH drop-in $SSH_DROPIN_TARGET routing every SSH connection through lollo-pipelock (compose/pipelock-proxy.yml)"
  done
}

# check_landing NAME RENDERED PROFILE -> the landing service (the landing page and
# the agent list), on while PROFILE (or any lollo page profile) is, keeps what
# compose/landing.yml gives it: a hardened sidecar (check_sidecar) on the default
# network only, with no mounts at all (the agent list lives in memory).
check_landing() {
  local name=$1 rendered=$2 svc
  check_sidecar "$name" "$rendered" "$3" landing compose/landing.yml
  svc=$(jq -c '.services.landing' <<<"$rendered")
  # default: cloudflared; agents (compose/networks.yml): the lollo executor in the app-server.
  jq -e '(.networks // {"default": null} | keys) == ["agents", "default"]' <<<"$svc" >/dev/null ||
    die "$name: landing must be on the default and agents networks only (compose/networks.yml)"
  jq -e '(.volumes // []) | length == 0' <<<"$svc" >/dev/null ||
    die "$name: landing must not mount anything (compose/landing.yml)"
}

# check_lollo_audience NAME RENDERED ENV_FILE -> every lollo service in the
# rendered config (lollo_services, so a new lollo page is held to it too)
# accepts only the lollo's Access application and origin:
# CF_ACCESS_AUD is the env file's CF_LOLLO_AUD, never Lettuce's CF_ACCESS_AUD,
# and PUBLIC_ORIGIN is its LOLLO_ORIGIN. Lettuce's token reaches the BFF in
# plain HTTP inside the namespace agents share; the lollo must refuse it.
check_lollo_audience() {
  local name=$1 rendered=$2 f=$3 s aud origin aud_key origin_key
  for s in $(lollo_services); do
    jq -e --arg s "$s" '.services | has($s)' <<<"$rendered" >/dev/null || continue
    # Mini Apps serves the lollo host from its owner listener, which has
    # variables of its own; check_mini_apps holds its apps listener.
    aud_key=CF_ACCESS_AUD origin_key=PUBLIC_ORIGIN
    [[ $s != lollo-mini-apps ]] || aud_key=OWNER_ACCESS_AUD origin_key=OWNER_ORIGIN
    aud=$(jq -r --arg s "$s" --arg k "$aud_key" '.services[$s].environment[$k] // ""' <<<"$rendered")
    origin=$(jq -r --arg s "$s" --arg k "$origin_key" '.services[$s].environment[$k] // ""' <<<"$rendered")
    [[ -n $aud && $aud == "$(env_get "$f" CF_LOLLO_AUD)" && $aud != "$(env_get "$f" CF_ACCESS_AUD)" ]] ||
      die "$name: $s must accept only the lollo's Access application ($aud_key = CF_LOLLO_AUD), never Lettuce's, whose token agents could catch"
    [[ $origin == "$(env_get "$f" LOLLO_ORIGIN)" ]] ||
      die "$name: $s must have $origin_key = LOLLO_ORIGIN, the lollo's own host"
  done
}

# notify_profiles PROFILES -> the senders' profiles in PROFILES, comma-separated:
# with any of them on, Compose runs the notifications service
notify_profiles() {
  local e list=''
  for e in "${NOTIFY_SOURCES[@]}"; do
    has_profile "$1" "${e#* }" && list+=${list:+,}${e#* }
  done
  printf '%s\n' "$list"
}

# check_notify_secrets NAME RENDERED ENV_FILE -> whatever the profiles, each
# sender's token (NOTIFY_TOKEN_<SOURCE>) is 64 lowercase hex characters, unlike
# every other token and LOLLO_EXECUTOR_TOKEN (which agents can read); and no
# service but NOTIFY_SERVICE and that sender holds a token's value, nor any
# service but NOTIFY_SERVICE the lollo's VAPID private key, anywhere in its
# rendered config (its environment, command, labels...). A token in the
# app-server would let agents send as that sender.
check_notify_secrets() {
  local name=$1 rendered=$2 f=$3 e src svc v k seen=()
  for e in "${NOTIFY_SOURCES[@]}"; do
    src=${e%% *}
    v=$(env_get "$f" "NOTIFY_TOKEN_$src")
    [[ $v =~ ^[0-9a-f]{64}$ ]] ||
      die "$name: NOTIFY_TOKEN_$src must be 64 lowercase hex characters (delete the line and run: lolloctl up $name)"
    [[ $v != "$(env_get "$f" LOLLO_EXECUTOR_TOKEN)" ]] ||
      die "$name: NOTIFY_TOKEN_$src must differ from LOLLO_EXECUTOR_TOKEN, which agents can read (delete the line and run: lolloctl up $name)"
    for k in "${seen[@]}"; do
      [[ $v != "${k#* }" ]] ||
        die "$name: NOTIFY_TOKEN_$src and NOTIFY_TOKEN_${k%% *} are equal; each sender needs its own (delete one line and run: lolloctl up $name)"
    done
    seen+=("$src $v")
  done
  for e in "${seen[@]}"; do
    src=${e%% *} v=${e#* }
    svc=$(printf '%s\n' "${NOTIFY_SOURCES[@]}" | awk -v s="$src" '$1 == s { print $2 }')
    k=$(holders "$rendered" "$v" "$NOTIFY_SERVICE" "$svc")
    [[ -z $k ]] || die "$name: $k hold(s) NOTIFY_TOKEN_$src; only $NOTIFY_SERVICE and $svc may (compose/notifications.yml)"
  done
  v=$(env_get "$f" LOLLO_VAPID_PRIVATE_KEY)
  k=$(holders "$rendered" "$v" "$NOTIFY_SERVICE")
  [[ -z $k ]] || die "$name: $k hold(s) LOLLO_VAPID_PRIVATE_KEY; only $NOTIFY_SERVICE may (compose/notifications.yml)"
}

# holders RENDERED VALUE SERVICE... -> the services, other than these, whose
# rendered config holds VALUE anywhere, comma-separated; nothing for an empty VALUE.
# VALUE is a secret, so it reaches jq through its environment, which only this
# user can read, never through argv (--arg), which every local user can.
holders() {
  local rendered=$1 value=$2
  shift 2
  [[ -n $value ]] || return 0
  HOLDERS_VALUE=$value jq -r '[.services | to_entries[] | select(.key as $k | $ARGS.positional | index($k) | not)
    | select(.value | tojson | contains($ENV.HOLDERS_VALUE)) | .key] | join(", ")' --args "$@" <<<"$rendered"
}

# check_notifications NAME RENDERED PROFILE -> the notifications service, on
# while PROFILE (or another sender's) is, keeps what compose/notifications.yml
# gives it: a hardened sidecar (check_sidecar) with no-new-privileges and memory
# and process limits, on the default network only, mounting only its own
# volume, notifications-data, at /data, never given the profile lists (a profile
# change would recreate it, and the vault would refuse erases meanwhile) nor a
# token for a sender named after itself.
check_notifications() {
  local name=$1 rendered=$2 s=$NOTIFY_SERVICE svc
  check_sidecar "$name" "$rendered" "$3" "$s" compose/notifications.yml
  svc=$(jq -c --arg s "$s" '.services[$s]' <<<"$rendered")
  jq -e '(.security_opt // []) | any(. == "no-new-privileges:true" or . == "no-new-privileges" or . == "no-new-privileges=true")' <<<"$svc" >/dev/null ||
    die "$name: $s must have no-new-privileges (compose/notifications.yml)"
  jq -e '((.mem_limit // "0") | tostring | . != "0" and . != "") and ((.pids_limit // 0) | tonumber > 0)' <<<"$svc" >/dev/null ||
    die "$name: $s must have a mem_limit and a pids_limit (compose/notifications.yml)"
  jq -e '(.networks // {"default": null} | keys) == ["default"]' <<<"$svc" >/dev/null ||
    die "$name: $s must be on the default network only (compose/notifications.yml)"
  jq -e '[(.volumes // [])[] | select(.type != "tmpfs") | {type, source, target}]
    == [{"type": "volume", "source": "notifications-data", "target": "/data"}]' <<<"$svc" >/dev/null ||
    die "$name: $s may mount only its volume notifications-data, at /data (compose/notifications.yml)"
  jq -e '(.environment // {}) | has("COMPOSE_PROFILES") or has("LOLLO_PROFILES") | not' <<<"$svc" >/dev/null ||
    die "$name: $s must not get COMPOSE_PROFILES or LOLLO_PROFILES; a profile change would recreate it (compose/notifications.yml)"
  # The service takes each NOTIFY_TOKEN_<SOURCE> as a sender; its own name is reserved.
  jq -e '(.environment // {}) | has("NOTIFY_TOKEN_NOTIFICATIONS") | not' <<<"$svc" >/dev/null ||
    die "$name: $s must not get NOTIFY_TOKEN_NOTIFICATIONS; no sender may be named after the service (compose/notifications.yml)"
}

# screen_profiles PROFILES -> the mail screen's callers' profiles in PROFILES,
# comma-separated: with any of them on, Compose runs the mail screen
screen_profiles() {
  local e list=''
  for e in "${SCREEN_SOURCES[@]}"; do
    has_profile "$1" "${e#* }" && list+=${list:+,}${e#* }
  done
  printf '%s\n' "$list"
}

# check_screen_secrets NAME RENDERED ENV_FILE -> whatever the profiles, each
# caller's token (SCREEN_TOKEN_<SOURCE>) is 64 lowercase hex characters, unlike
# every other caller's, LOLLO_EXECUTOR_TOKEN (which agents can read) and every
# NOTIFY_TOKEN_<SOURCE>; no service but SCREEN_SERVICE and that caller holds a
# token's value anywhere in its rendered config; and no service but
# SCREEN_SERVICE gets the model key, by name in its environment or, for a key
# of 8 characters or more, by value anywhere in its config. A token in the
# app-server would let agents spend the stack's model budget as that caller;
# the key, call the model on the operator's account.
check_screen_secrets() {
  local name=$1 rendered=$2 f=$3 e src svc v k seen=()
  for e in "${SCREEN_SOURCES[@]}"; do
    src=${e%% *}
    v=$(env_get "$f" "SCREEN_TOKEN_$src")
    [[ -n $v ]] || die "$name: SCREEN_TOKEN_$src is empty (run: lolloctl up $name, which makes it once)"
    [[ $v =~ ^[0-9a-f]{64}$ ]] ||
      die "$name: SCREEN_TOKEN_$src must be 64 lowercase hex characters (delete the line and run: lolloctl up $name)"
    [[ $v != "$(env_get "$f" LOLLO_EXECUTOR_TOKEN)" ]] ||
      die "$name: SCREEN_TOKEN_$src must differ from LOLLO_EXECUTOR_TOKEN, which agents can read (delete the line and run: lolloctl up $name)"
    for k in "${NOTIFY_SOURCES[@]}"; do
      [[ $v != "$(env_get "$f" "NOTIFY_TOKEN_${k%% *}")" ]] ||
        die "$name: SCREEN_TOKEN_$src must differ from NOTIFY_TOKEN_${k%% *}; each token has one use (delete the line and run: lolloctl up $name)"
    done
    for k in "${seen[@]}"; do
      [[ $v != "${k#* }" ]] ||
        die "$name: SCREEN_TOKEN_$src and SCREEN_TOKEN_${k%% *} are equal; each caller needs its own (delete one line and run: lolloctl up $name)"
    done
    seen+=("$src $v")
  done
  for e in "${seen[@]}"; do
    src=${e%% *} v=${e#* }
    svc=$(printf '%s\n' "${SCREEN_SOURCES[@]}" | awk -v s="$src" '$1 == s { print $2 }')
    k=$(holders "$rendered" "$v" "$SCREEN_SERVICE" "$svc")
    [[ -z $k ]] || die "$name: $k hold(s) SCREEN_TOKEN_$src; only $SCREEN_SERVICE and $svc may (compose/mail-screen.yml)"
  done
  k=$(jq -r --arg s "$SCREEN_SERVICE" '[.services | to_entries[] | select(.key != $s)
    | select((.value.environment // {}) | has("MAIL_SCREEN_API_KEY")) | .key] | join(", ")' <<<"$rendered")
  [[ -z $k ]] || die "$name: $k get(s) MAIL_SCREEN_API_KEY; only $SCREEN_SERVICE may (compose/mail-screen.yml)"
  v=$(mail_screen_key) || exit 1
  if ((${#v} >= 8)); then
    k=$(holders "$rendered" "$v" "$SCREEN_SERVICE")
    [[ -z $k ]] || die "$name: $k hold(s) the mail screen's model key; only $SCREEN_SERVICE may (compose/mail-screen.yml)"
  fi
}

# check_mail_screen NAME RENDERED PROFILE ENV_FILE -> the mail screen, on while
# PROFILE (or another caller's) is, keeps what compose/mail-screen.yml gives it:
# a hardened sidecar (check_sidecar) with no-new-privileges and memory and
# process limits, the image's non-root user, on the default network only, with
# no volume or host path at all, never given the profile lists (a profile change
# would recreate it) nor a token for a caller named after itself; and the
# stack's model settings (mail_screen_setting) are well formed: an http(s) URL
# and a model name without spaces, or none, and a positive daily cap.
check_mail_screen() {
  local name=$1 rendered=$2 f=$4 s=$SCREEN_SERVICE svc v
  check_sidecar "$name" "$rendered" "$3" "$s" compose/mail-screen.yml
  svc=$(jq -c --arg s "$s" '.services[$s]' <<<"$rendered")
  jq -e '(.security_opt // []) | any(. == "no-new-privileges:true" or . == "no-new-privileges" or . == "no-new-privileges=true")' <<<"$svc" >/dev/null ||
    die "$name: $s must have no-new-privileges (compose/mail-screen.yml)"
  jq -e '((.mem_limit // "0") | tostring | . != "0" and . != "") and ((.pids_limit // 0) | tonumber > 0)' <<<"$svc" >/dev/null ||
    die "$name: $s must have a mem_limit and a pids_limit (compose/mail-screen.yml)"
  jq -e '(.user // "") | tostring | test("^(0|root)(:.*)?$") | not' <<<"$svc" >/dev/null ||
    die "$name: $s must run as its image's non-root user (compose/mail-screen.yml)"
  jq -e '(.networks // {"default": null} | keys) == ["default"]' <<<"$svc" >/dev/null ||
    die "$name: $s must be on the default network only (compose/mail-screen.yml)"
  jq -e '[(.volumes // [])[] | select(.type != "tmpfs")] | length == 0' <<<"$svc" >/dev/null ||
    die "$name: $s must not mount anything; it keeps no mail (compose/mail-screen.yml)"
  jq -e '(.environment // {}) | has("COMPOSE_PROFILES") or has("LOLLO_PROFILES") | not' <<<"$svc" >/dev/null ||
    die "$name: $s must not get COMPOSE_PROFILES or LOLLO_PROFILES; a profile change would recreate it (compose/mail-screen.yml)"
  # The service takes each SCREEN_TOKEN_<SOURCE> as a caller; its own name is reserved.
  jq -e '(.environment // {}) | has("SCREEN_TOKEN_MAIL_SCREEN") | not' <<<"$svc" >/dev/null ||
    die "$name: $s must not get SCREEN_TOKEN_MAIL_SCREEN; no caller may be named after the service (compose/mail-screen.yml)"
  v=$(mail_screen_setting "$f" MAIL_SCREEN_URL)
  [[ -z $v || $v =~ ^https?://[^[:space:]]+$ ]] ||
    die "$name: MAIL_SCREEN_URL must be an http:// or https:// URL, not '$(printable "$v")' (config.env, or the stack's stack.env)"
  v=$(mail_screen_setting "$f" MAIL_SCREEN_MODEL)
  [[ $v =~ ^[[:graph:]]*$ ]] ||
    die "$name: MAIL_SCREEN_MODEL must be a model name without spaces, not '$(printable "$v")' (config.env, or the stack's stack.env)"
  v=$(mail_screen_setting "$f" MAIL_SCREEN_DAILY_CAP)
  [[ -z $v || $v =~ ^[1-9][0-9]{0,6}$ ]] ||
    die "$name: MAIL_SCREEN_DAILY_CAP must be a whole number from 1, not '$(printable "$v")' (config.env, or the stack's stack.env)"
}

# check_news_radar NAME RENDERED -> the News Radar service keeps what
# compose/news-radar.yml gives it: a hardened sidecar (check_sidecar) on the default
# network only, mounting only its own volume, news-radar-data, at /data.
check_news_radar() {
  local name=$1 rendered=$2 svc
  check_sidecar "$name" "$rendered" lollo-news-radar lollo-news-radar compose/news-radar.yml
  svc=$(jq -c '.services["lollo-news-radar"]' <<<"$rendered")
  # default: cloudflared and its fetches; agents (compose/networks.yml): the app-server.
  jq -e '(.networks // {"default": null} | keys) == ["agents", "default"]' <<<"$svc" >/dev/null ||
    die "$name: lollo-news-radar must be on the default and agents networks only (compose/networks.yml)"
  jq -e '[(.volumes // [])[] | select(.type != "tmpfs") | {type, source, target}]
    == [{"type": "volume", "source": "news-radar-data", "target": "/data"}]' <<<"$svc" >/dev/null ||
    die "$name: lollo-news-radar may mount only its volume news-radar-data, at /data (compose/news-radar.yml)"
}

# outlook_signin_members NAME RENDERED -> the services on the Outlook sign-in
# network, one per line, sorted: those naming `outlook-signin`, or any network
# Compose names lollo-NAME_outlook-signin, the network's own name
outlook_signin_members() {
  jq -r --arg n "lollo-$1_outlook-signin" '[.networks // {} | to_entries[] | select(.key == "outlook-signin" or .value.name == $n) | .key] as $nets
    | .services | to_entries[] | select(.value.networks // {} | keys | any(. as $k | $nets | index($k))) | .key' <<<"$2" | sort
}

# check_outlook NAME RENDERED ENV_FILE -> the Outlook services keep what
# compose/outlook.yml gives them (outlook/README.md, "Rules"):
# - lollo-outlook: a hardened sidecar on the default, agents and outlook-signin
#   networks only, mounting only its volume at /data; the key that seals the
#   session there (OUTLOOK_SECRET) at least 32 characters;
# - lollo-outlook-signin, the sign-in browser: hardened, no-new-privileges and
#   memory and process limits, no volume at all, the outlook-signin network only,
#   the browser engine's seccomp profile and no other, nothing unconfined, not
#   root, and no switch that turns Chromium's sandbox off;
# - OUTLOOK_SIGNIN_SECRET at least 43 base64url characters;
# - the outlook-signin network internal, with exactly those two on it.
check_outlook() {
  local name=$1 rendered=$2 k svc members
  check_sidecar "$name" "$rendered" lollo-outlook lollo-outlook compose/outlook.yml
  svc=$(jq -c '.services["lollo-outlook"]' <<<"$rendered")
  # default: Outlook's API and cloudflared; agents (compose/networks.yml): the
  # app-server; outlook-signin: the sign-in browser, which it drives and proxies.
  jq -e '(.networks // {"default": null} | keys) == ["agents", "default", "outlook-signin"]' <<<"$svc" >/dev/null ||
    die "$name: lollo-outlook must be on the default, agents and outlook-signin networks only (compose/outlook.yml, compose/networks.yml)"
  jq -e '[(.volumes // [])[] | select(.type != "tmpfs") | {type, source, target}]
    == [{"type": "volume", "source": "outlook-data", "target": "/data"}]' <<<"$svc" >/dev/null ||
    die "$name: lollo-outlook may mount only its volume outlook-data, at /data (compose/outlook.yml)"
  k=$(env_get "$3" OUTLOOK_SECRET)
  ((${#k} >= 32)) || die "$name: OUTLOOK_SECRET must be at least 32 characters (delete the line and run: lolloctl up $name)"
  [[ $(env_get "$3" OUTLOOK_SIGNIN_SECRET) =~ $BROWSER_SECRET_RE ]] ||
    die "$name: OUTLOOK_SIGNIN_SECRET must be at least 43 base64url characters (delete the line and run: lolloctl up $name)"
  check_sidecar "$name" "$rendered" lollo-outlook lollo-outlook-signin compose/outlook.yml
  svc=$(jq -c '.services["lollo-outlook-signin"]' <<<"$rendered")
  jq -e '(.security_opt // []) | any(. == "no-new-privileges:true" or . == "no-new-privileges" or . == "no-new-privileges=true")' <<<"$svc" >/dev/null ||
    die "$name: lollo-outlook-signin must have no-new-privileges (compose/outlook.yml)"
  jq -e '((.mem_limit // "0") | tostring | . != "0" and . != "") and ((.pids_limit // 0) | tonumber > 0)' <<<"$svc" >/dev/null ||
    die "$name: lollo-outlook-signin must have a mem_limit and a pids_limit (compose/outlook.yml)"
  jq -e '[(.volumes // [])[] | select(.type != "tmpfs")] | length == 0' <<<"$svc" >/dev/null ||
    die "$name: lollo-outlook-signin must not mount anything; Microsoft's pages run there, and the session is lollo-outlook's (compose/outlook.yml)"
  jq -e '(.networks // {"default": null} | keys) == ["outlook-signin"]' <<<"$svc" >/dev/null ||
    die "$name: lollo-outlook-signin must be on the outlook-signin network only; its only way out is lollo-outlook's proxy (compose/outlook.yml)"
  jq -e --arg p "seccomp=$LOLLO_HOME/$BROWSER_SECCOMP" '[(.security_opt // [])[] | select(test("^seccomp[=:]"))] == [$p]' <<<"$svc" >/dev/null ||
    die "$name: lollo-outlook-signin must run with seccomp=$LOLLO_HOME/$BROWSER_SECCOMP and no other seccomp profile; Chromium's sandbox needs it (compose/outlook.yml)"
  [[ -f $LOLLO_HOME/$BROWSER_SECCOMP ]] || die "$name: the sign-in browser's seccomp profile $LOLLO_HOME/$BROWSER_SECCOMP is missing"
  k=$(jq -r '[(.security_opt // [])[] | select(test("unconfined|disable"; "i"))] | join(", ")' <<<"$svc")
  [[ -z $k ]] || die "$name: lollo-outlook-signin must not set $k; it weakens Chromium's sandbox or its container (compose/outlook.yml)"
  jq -e '(.user // "") | test("^(0|root)(:|$)") | not' <<<"$svc" >/dev/null ||
    die "$name: lollo-outlook-signin must not run as root; Chromium's sandbox runs as its image's user (compose/outlook.yml)"
  k=$(jq -r '[((.command // []), (.entrypoint // []) | if type == "array" then .[] else . end),
      ((.environment // {}) | to_entries[] | select(.key != "OUTLOOK_SIGNIN_SECRET") | "\(.key)=\(.value // "")")
    | select(test("no[-_]?sandbox|disable[-_][a-z_-]*sandbox|no-zygote|chromium_?sandbox"; "i"))] | join(", ")' <<<"$svc")
  [[ -z $k ]] || die "$name: lollo-outlook-signin must not turn Chromium's sandbox off ($k); see outlook/signin/README.md"
  members=$(outlook_signin_members "$name" "$rendered" | paste -sd, -)
  [[ $members == lollo-outlook,lollo-outlook-signin ]] ||
    die "$name: only lollo-outlook and lollo-outlook-signin may join the outlook-signin network, and both must (found: ${members:-none})"
  jq -e '.networks["outlook-signin"].internal == true' <<<"$rendered" >/dev/null ||
    die "$name: the outlook-signin network must be internal; the sign-in browser's only way out is lollo-outlook's proxy (compose/outlook.yml)"
}

# check_mini_apps NAME RENDERED ENV_FILE -> the Mini Apps service keeps what
# compose/mini-apps.yml gives it (mini-apps/README.md, "Rules"): a hardened
# sidecar on the default and agents networks only, mounting only its own
# volume, mini-apps-data, at /data; the apps host's own audience and origin,
# set and distinct from the lollo's and Lettuce's, so a token from the apps
# host, where agent-written code runs, opens nothing else; and no profile list
# or proxy setting.
check_mini_apps() {
  local name=$1 rendered=$2 f=$3 svc aud k
  check_sidecar "$name" "$rendered" lollo-mini-apps lollo-mini-apps compose/mini-apps.yml
  svc=$(jq -c '.services["lollo-mini-apps"]' <<<"$rendered")
  # default: cloudflared; agents (compose/networks.yml): the app-server, for /mcp.
  jq -e '(.networks // {"default": null} | keys) == ["agents", "default"]' <<<"$svc" >/dev/null ||
    die "$name: lollo-mini-apps must be on the default and agents networks only (compose/networks.yml)"
  jq -e '[(.volumes // [])[] | select(.type != "tmpfs") | {type, source, target}]
    == [{"type": "volume", "source": "mini-apps-data", "target": "/data"}]' <<<"$svc" >/dev/null ||
    die "$name: lollo-mini-apps may mount only its volume mini-apps-data, at /data (compose/mini-apps.yml)"
  for k in APPS_HOSTNAME APPS_ORIGIN CF_APPS_AUD; do
    [[ -n $(env_get "$f" "$k") ]] ||
      die "$name: $k is empty: Mini Apps has no host yet; run: lolloctl profiles $name $(env_get "$f" COMPOSE_PROFILES) (or apply), which makes it"
  done
  aud=$(jq -r '.environment.CF_ACCESS_AUD // ""' <<<"$svc")
  [[ $aud == "$(env_get "$f" CF_APPS_AUD)" ]] ||
    die "$name: lollo-mini-apps must accept only the apps host's Access application (CF_ACCESS_AUD = CF_APPS_AUD)"
  [[ $aud != "$(env_get "$f" CF_LOLLO_AUD)" && $aud != "$(env_get "$f" CF_ACCESS_AUD)" ]] ||
    die "$name: CF_APPS_AUD must differ from CF_LOLLO_AUD and CF_ACCESS_AUD: agent-written apps run on the apps host, and its token must open nothing else"
  [[ $(jq -r '.environment.PUBLIC_ORIGIN // ""' <<<"$svc") == "$(env_get "$f" APPS_ORIGIN)" ]] ||
    die "$name: lollo-mini-apps must have PUBLIC_ORIGIN = APPS_ORIGIN, the apps host"
  k=$(jq -r '[.environment // {} | keys[] | select(test("^(COMPOSE_PROFILES|LOLLO_PROFILES|HTTPS?_PROXY|https?_proxy|NO_PROXY|no_proxy|ALL_PROXY|all_proxy)$"))] | join(", ")' <<<"$svc")
  [[ -z $k ]] || die "$name: lollo-mini-apps must not get $k (compose/mini-apps.yml)"
}

# browser_network_members NAME RENDERED -> the services on the browser's
# network, one per line, sorted: those naming `browser`, or any network Compose
# names lollo-NAME_browser, the network's own name
browser_network_members() {
  jq -r --arg n "lollo-$1_browser" '[.networks // {} | to_entries[] | select(.key == "browser" or .value.name == $n) | .key] as $nets
    | .services | to_entries[] | select(.value.networks // {} | keys | any(. as $k | $nets | index($k))) | .key' <<<"$2" | sort
}

# BROWSER_SECCOMP: the engine's seccomp profile, under the code (in release
# mode the lolloctl image carries it). Compose reads it and sends its JSON.
BROWSER_SECCOMP=browser/engine/seccomp.json

# check_browser NAME RENDERED -> the browser's three services keep what
# compose/browser.yml gives them (browser/README.md, Rules):
# - all three: a hardened sidecar (check_sidecar) with no-new-privileges and
#   memory and process limits;
# - the engine (lollo-browser-engine): no volume at all, the `browser` network
#   only, our seccomp profile and no other, nothing unconfined, not root, and
#   no switch that turns Chromium's sandbox off in its command, entrypoint or
#   environment;
# - lollo-browser: the default, agents and `browser` networks, and only its
#   volume, browser-data, at /data;
# - lollo-browser-pipelock, the engine's only way out: PIPELOCK_ROLE=browser,
#   no PIPELOCK_ALLOW_PRIVATE, the default and `browser` networks, and only its
#   volume, browser-pipelock-data, at /data;
# and the `browser` network internal, with exactly the engine, lollo-browser
# and lollo-browser-pipelock on it; the engine and its pipelock refuse the
# stack's own hosts.
check_browser() {
  local name=$1 rendered=$2 engine svc s k members
  for s in lollo-browser-engine lollo-browser lollo-browser-pipelock; do
    check_sidecar "$name" "$rendered" lollo-browser "$s" compose/browser.yml
    svc=$(jq -c --arg s "$s" '.services[$s]' <<<"$rendered")
    jq -e '(.security_opt // []) | any(. == "no-new-privileges:true" or . == "no-new-privileges" or . == "no-new-privileges=true")' <<<"$svc" >/dev/null ||
      die "$name: $s must have no-new-privileges (compose/browser.yml)"
    jq -e '((.mem_limit // "0") | tostring | . != "0" and . != "") and ((.pids_limit // 0) | tonumber > 0)' <<<"$svc" >/dev/null ||
      die "$name: $s must have a mem_limit and a pids_limit (compose/browser.yml)"
  done
  engine=$(jq -c '.services["lollo-browser-engine"]' <<<"$rendered")
  jq -e '[(.volumes // [])[] | select(.type != "tmpfs")] | length == 0' <<<"$engine" >/dev/null ||
    die "$name: lollo-browser-engine must not mount anything; pages run there, so it holds no data (compose/browser.yml)"
  jq -e '(.networks // {"default": null} | keys) == ["browser"]' <<<"$engine" >/dev/null ||
    die "$name: lollo-browser-engine must be on the browser network only; its only way out is lollo-browser-pipelock (compose/browser.yml)"
  jq -e --arg p "seccomp=$LOLLO_HOME/$BROWSER_SECCOMP" '[(.security_opt // [])[] | select(test("^seccomp[=:]"))] == [$p]' <<<"$engine" >/dev/null ||
    die "$name: lollo-browser-engine must run with seccomp=$LOLLO_HOME/$BROWSER_SECCOMP and no other seccomp profile; Chromium's sandbox needs it (compose/browser.yml)"
  [[ -f $LOLLO_HOME/$BROWSER_SECCOMP ]] || die "$name: the engine's seccomp profile $LOLLO_HOME/$BROWSER_SECCOMP is missing"
  k=$(jq -r '[(.security_opt // [])[] | select(test("unconfined|disable"; "i"))] | join(", ")' <<<"$engine")
  [[ -z $k ]] || die "$name: lollo-browser-engine must not set $k; on Ubuntu an unconfined AppArmor profile breaks Chromium's sandbox, and the rest weaken its container (compose/browser.yml)"
  jq -e '(.user // "") | test("^(0|root)(:|$)") | not' <<<"$engine" >/dev/null ||
    die "$name: lollo-browser-engine must not run as root; Chromium's sandbox runs as its image's user (compose/browser.yml)"
  k=$(jq -r '[((.command // []), (.entrypoint // []) | if type == "array" then .[] else . end),
      ((.environment // {}) | to_entries[] | select(.key != "BROWSER_ENGINE_SECRET") | "\(.key)=\(.value // "")")
    | select(test("no[-_]?sandbox|disable[-_][a-z_-]*sandbox|no-zygote|chromium_?sandbox"; "i"))] | join(", ")' <<<"$engine")
  [[ -z $k ]] || die "$name: lollo-browser-engine must not turn Chromium's sandbox off ($k); see browser/README.md"
  svc=$(jq -c '.services["lollo-browser"]' <<<"$rendered")
  jq -e '(.networks // {} | keys) == ["agents", "browser", "default"]' <<<"$svc" >/dev/null ||
    die "$name: lollo-browser must be on the default, agents and browser networks only (compose/browser.yml, compose/networks.yml)"
  jq -e '[(.volumes // [])[] | select(.type != "tmpfs") | {type, source, target}]
    == [{"type": "volume", "source": "browser-data", "target": "/data"}]' <<<"$svc" >/dev/null ||
    die "$name: lollo-browser may mount only its volume browser-data, at /data (compose/browser.yml)"
  # The browser's own pipelock: never a private destination, never on agents.
  svc=$(jq -c '.services["lollo-browser-pipelock"]' <<<"$rendered")
  jq -e '(.environment.PIPELOCK_ROLE // "") == "browser"' <<<"$svc" >/dev/null ||
    die "$name: lollo-browser-pipelock must run with PIPELOCK_ROLE=browser (compose/browser.yml)"
  jq -e '.environment | has("PIPELOCK_ALLOW_PRIVATE") | not' <<<"$svc" >/dev/null ||
    die "$name: lollo-browser-pipelock must not get PIPELOCK_ALLOW_PRIVATE; pages must never reach a private destination (compose/browser.yml)"
  jq -e '(.networks // {} | keys) == ["browser", "default"]' <<<"$svc" >/dev/null ||
    die "$name: lollo-browser-pipelock must be on the default and browser networks only (compose/browser.yml)"
  jq -e '[(.volumes // [])[] | select(.type != "tmpfs") | {type, source, target}]
    == [{"type": "volume", "source": "browser-pipelock-data", "target": "/data"}]' <<<"$svc" >/dev/null ||
    die "$name: lollo-browser-pipelock may mount only its volume browser-pipelock-data, at /data (compose/browser.yml)"
  members=$(browser_network_members "$name" "$rendered" | paste -sd, -)
  [[ $members == lollo-browser,lollo-browser-engine,lollo-browser-pipelock ]] ||
    die "$name: only lollo-browser-engine, lollo-browser and lollo-browser-pipelock may join the browser network, and all three must (found: ${members:-none})"
  jq -e '.networks.browser.internal == true' <<<"$rendered" >/dev/null ||
    die "$name: the browser network must be internal; the engine's only way out is lollo-browser-pipelock (compose/browser.yml)"
  # Both layers refuse the stack's own hosts and its Access team domain, or a
  # task holding the person's Google session could sign in to their pages.
  # Another stack's hosts may be missing until that stack's next `up`.
  local own list h missing
  own=$(stack_hosts "$(stack_env "$name")")
  for h in $own; do
    [[ $h =~ $DENY_HOST_RE ]] ||
      die "$name: '$(printable "$h")' is not a host name, so pipelock and the browser cannot refuse it; fix PUBLIC_ORIGIN, LOLLO_HOSTNAME or CF_ACCESS_TEAM_DOMAIN in its stack.env"
  done
  for s in lollo-browser-pipelock lollo-browser-engine; do
    list=$(jq -r --arg s "$s" '.services[$s].environment.LOLLO_DENY_HOSTS // ""' <<<"$rendered")
    missing=""
    for h in $own; do
      [[ ",$list," == *",$h,"* ]] || missing+=" $h"
    done
    [[ -z $missing ]] ||
      die "$name: $s must have the stack's own hosts in LOLLO_DENY_HOSTS (missing:$missing); an agent's browser task could otherwise sign in to the person's pages (compose/browser.yml)"
  done
}

# check_gmail_triggers NAME RENDERED STATE_DIR -> the gmail-triggers service keeps
# what compose/gmail-triggers.yml gives it: hardened (check_hardened), one host
# path (STATE_DIR/lollo/gmail-triggers), the Google volumes read-only and
# nothing else; and nothing else reaches the rules: no other bind mount or
# volume device at, in or above STATE_DIR/lollo, and no symlink on the way there.
check_gmail_triggers() {
  local name=$1 rendered=$2 state=${3%/} svc lollo k p o
  lollo=$state/lollo
  svc=$(jq -c '.services["lollo-gmail-triggers"] // empty' <<<"$rendered")
  [[ -n $svc ]] || die "$name: the lollo-gmail-triggers profile is on but lollo-gmail-triggers is not in the rendered config (compose/gmail-triggers.yml)"
  check_hardened "$name" lollo-gmail-triggers "$svc"
  k=$(jq -c '[(.volumes // [])[] | select(.type == "bind") | [.source, .target]]' <<<"$svc")
  [[ $k == "$(jq -cn --arg s "$lollo/gmail-triggers" '[[$s, "/data"]]')" ]] ||
    die "$name: lollo-gmail-triggers may mount from the host only $lollo/gmail-triggers (at /data)"
  jq -e '[(.volumes // [])[] | select(.source == "google-creds" or .source == "google-policy") | select(.read_only != true)] | length == 0' <<<"$svc" >/dev/null ||
    die "$name: lollo-gmail-triggers must mount google-creds and google-policy read-only"
  k=$(jq -r '[(.volumes // [])[] | select(.type != "bind")
    | select(.source != "google-creds" and .source != "google-policy") | .source // .type] | join(", ")' <<<"$svc")
  [[ -z $k ]] || die "$name: lollo-gmail-triggers must not mount $k; only its state and the Google volumes"
  for p in "$state" "$lollo" "$lollo/gmail-triggers"; do
    [[ ! -L $p ]] || die "$name: $p is a symlink; Docker would follow it, so the gmail-triggers rules need real directories"
  done
  while IFS=$'\t' read -r k p; do
    ! reaches "$p" "$lollo" || die "$name: $k mounts $p, which reaches $lollo, where the gmail-triggers rules live; only lollo-gmail-triggers may"
  done < <(jq -r '.services | to_entries[] | select(.key != "lollo-gmail-triggers") | .key as $k
    | (.value.volumes // [])[] | select(.type == "bind") | [$k, .source] | @tsv' <<<"$rendered")
  while IFS=$'\t' read -r k p o; do
    if [[ $p != /* ]]; then
      [[ $o != *bind* ]] || die "$name: volume $k binds the relative path $p; use an absolute one"
      continue
    fi
    ! reaches "$p" "$lollo" || die "$name: volume $k is bound to $p, which reaches $lollo, where the gmail-triggers rules live"
  done < <(jq -r '(.volumes // {}) | to_entries[] | select(.value.driver_opts.device != null)
    | [.key, .value.driver_opts.device, (.value.driver_opts.o // "")] | @tsv' <<<"$rendered")
}

# check_code_server NAME RENDERED STATE_DIR -> the code editor's three services
# keep what compose/code-server.yml gives them (code-server/README.md, "Security mechanisms"):
# - the gate (lollo-code-server): a hardened sidecar (check_sidecar), on default only,
#   with the editor's socket read-only as its one mount;
# - the editor (lollo-code-server-editor): hardened, the workspaces as its one host
#   path, its own volume, the SSH keys and its socket, on code-exec only,
#   listening only on its socket (no port: it has no Access check), started
#   without the port proxy, extensions or a marketplace, and with nothing that
#   switches workspace trust off or trusts other origins; each flag that matters
#   appears once, in the `--flag value` form, since code-server takes the last;
# - the shell (lollo-code-server-exec): isolated (check_isolated) without NET_RAW, the
#   workspaces and the agents' tools as its host paths, the SSH keys read-only,
#   on code-exec and code-egress only, never the stack's default network;
# and nobody else on their networks, of which only code-egress leads out.
check_code_server() {
  local name=$1 rendered=$2 state=${3%/} gate editor shell k p net members
  gate=$(jq -c '.services["lollo-code-server"] // empty' <<<"$rendered")
  editor=$(jq -c '.services["lollo-code-server-editor"] // empty' <<<"$rendered")
  shell=$(jq -c '.services["lollo-code-server-exec"] // empty' <<<"$rendered")
  for k in lollo-code-server lollo-code-server-editor lollo-code-server-exec; do
    jq -e --arg s "$k" '.services | has($s)' <<<"$rendered" >/dev/null ||
      die "$name: the lollo-code-server profile is on but $k is not in the rendered config (compose/code-server.yml)"
  done

  check_sidecar "$name" "$rendered" lollo-code-server lollo-code-server compose/code-server.yml
  jq -e '(.networks // {} | keys) == ["default"]' <<<"$gate" >/dev/null ||
    die "$name: lollo-code-server (the gate) must be on the default network only"
  k=$(jq -c '[(.volumes // [])[] | [.type, .source, .target, (.read_only // false)]]' <<<"$gate")
  [[ $k == '[["volume","code-server-sock","/run/code-server",true]]' ]] ||
    die "$name: lollo-code-server (the gate) may mount only the volume code-server-sock, read-only (at /run/code-server)"

  check_hardened "$name" lollo-code-server-editor "$editor"
  k=$(jq -c '[(.volumes // [])[] | select(.type == "bind") | [.source, .target]]' <<<"$editor")
  [[ $k == "$(jq -cn --arg w "$state/workspaces" '[[$w, "/work"]]')" ]] ||
    die "$name: lollo-code-server-editor may mount from the host only $state/workspaces (at /work)"
  k=$(jq -c '[(.volumes // [])[] | select(.type == "volume") | [.source, .target, (.read_only // false)]] | sort' <<<"$editor")
  [[ $k == '[["code-exec-keys","/keys",false],["code-server-data","/data",false],["code-server-sock","/run/code-server",false]]' ]] ||
    die "$name: lollo-code-server-editor may mount only the volumes code-server-data (at /data), code-exec-keys (at /keys) and code-server-sock (at /run/code-server)"
  jq -e '(.networks // {} | keys) == ["code-exec"]' <<<"$editor" >/dev/null ||
    die "$name: lollo-code-server-editor must be on the code-exec network only"
  # once FLAG VALUE: FLAG appears exactly once, followed by VALUE, and never as FLAG=...
  jq -e 'def once($f; $v): ([.[] | select(. == $f)] | length == 1) and (any(.[]; startswith($f + "=")) | not)
      and (index($f) as $i | $v == null or .[$i + 1] == $v);
    (.command // []) | once("--socket"; "/run/code-server/editor.sock") and once("--auth"; "none")
    and once("--disable-proxy"; null) and once("--extensions-dir"; "/opt/lollo-editor/no-extensions")
    and once("--user-data-dir"; "/data/user") and once("--config"; "/opt/lollo-editor/config.yaml")' <<<"$editor" >/dev/null ||
    die "$name: lollo-code-server-editor must run with --socket /run/code-server/editor.sock, --auth none, --disable-proxy, --extensions-dir /opt/lollo-editor/no-extensions, --user-data-dir /data/user and --config /opt/lollo-editor/config.yaml, each once (compose/code-server.yml)"
  k=$(jq -r '[(.command // [])[] | select(test("^--(bind-addr|socket-fd|disable-workspace-trust|link|proxy-domain|trusted-origins|enable-proposed-api|install-extension|github-auth|builtin-extensions-dir|abs-proxy-base-path)(=|$)"))]
    | join(", ")' <<<"$editor")
  [[ -z $k ]] || die "$name: lollo-code-server-editor must not run with $k (compose/code-server.yml)"
  jq -e '(.environment // {}).EXTENSIONS_GALLERY == "{}"' <<<"$editor" >/dev/null ||
    die "$name: lollo-code-server-editor must have EXTENSIONS_GALLERY={} (no marketplace)"

  check_isolated "$name" lollo-code-server-exec "$shell"
  jq -e '(.cap_drop // []) | (index("NET_RAW") or index("ALL"))' <<<"$shell" >/dev/null ||
    die "$name: lollo-code-server-exec must drop NET_RAW"
  k=$(jq -c '[(.volumes // [])[] | select(.type == "bind") | [.source, .target]] | sort' <<<"$shell")
  [[ $k == "$(jq -cn --arg w "$state/workspaces" --arg t "$state/tools" '[[$t, "/opt/agent-tools"], [$w, "/work"]]')" ]] ||
    die "$name: lollo-code-server-exec may mount from the host only $state/workspaces (at /work) and $state/tools (at /opt/agent-tools)"
  k=$(jq -c '[(.volumes // [])[] | select(.type == "volume") | [.source, .target, (.read_only // false)]]' <<<"$shell")
  [[ $k == '[["code-exec-keys","/keys",true]]' ]] ||
    die "$name: lollo-code-server-exec may mount only the volume code-exec-keys, read-only (at /keys)"
  jq -e '(.networks // {} | keys) == ["code-egress", "code-exec"]' <<<"$shell" >/dev/null ||
    die "$name: lollo-code-server-exec must be on the code-exec and code-egress networks only"

  for net in code-exec:lollo-code-server-editor,lollo-code-server-exec code-egress:lollo-code-server-exec; do
    members=$(jq -r --arg n "${net%%:*}" '[.services | to_entries[] | select(.value.networks // {} | has($n)) | .key]
      | sort | join(",")' <<<"$rendered")
    [[ $members == "${net#*:}" ]] ||
      die "$name: only ${net#*:} may join the ${net%%:*} network (found: ${members:-none})"
  done
  jq -e '.networks["code-exec"].internal == true' <<<"$rendered" >/dev/null ||
    die "$name: the code-exec network must be internal (compose/code-server.yml)"
  for p in "$state" "$state/workspaces" "$state/tools"; do
    [[ ! -L $p ]] || die "$name: $p is a symlink; Docker would follow it into the code editor's containers"
  done
}
