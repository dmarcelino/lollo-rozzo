#!/bin/sh
# Creates the receipt-signing key on the first start, writes the config with
# the stack's blocklist (and, for the agents' instance, the private
# destinations the operator allows), then runs the proxy.
# The key is never replaced: receipts already written are verified against it.
set -euf
umask 077

BASE=/etc/pipelock/pipelock.yaml
SHIPPED=/etc/pipelock/shipped-blocklist
CONFIG=/tmp/pipelock.yaml
KEY=/data/keys/receipt-signing.json
MARKER='    # @lollo-blocklist@'
EXEMPT_MARKER='  # @lollo-response-exempt@'
MAX_DENY=500
MAX_ALLOW=500
HOST_RE='[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*'

die() {
  echo "lollo-pipelock: $*" >&2
  exit 2
}

# PIPELOCK_ROLE: which consumer this instance serves, from compose/.
#   agents   lollo-pipelock, the app-server's namespace's only way out; it may
#            reach the private destinations in PIPELOCK_ALLOW_PRIVATE.
#   browser  lollo-browser-pipelock, the browser's engine's only way out; it
#            never reaches a private destination, whatever it is given.
role=${PIPELOCK_ROLE:-}
case $role in
  agents | browser) ;;
  *) die "PIPELOCK_ROLE must be agents or browser; not '$role'" ;;
esac
if [ "$role" = browser ]; then
  [ -z "${PIPELOCK_ALLOW_PRIVATE+set}" ] ||
    die "the browser's pipelock never reaches private destinations; PIPELOCK_ALLOW_PRIVATE must not be set"
  ! grep -Eq '^(trusted_domains|ssrf):' "$BASE" ||
    die "$BASE has trusted_domains or ssrf; the browser's pipelock never reaches private destinations"
fi

# PIPELOCK_ALLOW_PRIVATE (agents only): from lolloctl (pipelock_direct), the
# private destinations agents may reach, comma-separated: host names (into
# trusted_domains), .domain suffixes (the domain and *.domain), IPv4 or IPv6
# addresses and CIDR ranges (into ssrf.ip_allowlist). Refused whole when one
# entry is malformed, so a bad value never half-applies.
names=""
ranges=""
allow=${PIPELOCK_ALLOW_PRIVATE:-}
n=0
if [ -n "$allow" ]; then
  case $allow in ,* | *, | *,,*) die "PIPELOCK_ALLOW_PRIVATE has an empty entry" ;; esac
  for a in $(printf '%s' "$allow" | tr ',' ' '); do
    if printf '%s\n' "$a" | grep -Eqx '([0-9]{1,3}\.){3}[0-9]{1,3}(/[0-9]{1,2})?'; then
      case $a in */*) ranges="$ranges $a" ;; *) ranges="$ranges $a/32" ;; esac
    elif printf '%s\n' "$a" | grep -Eqx '[0-9a-f:]*:[0-9a-f:.]*(/[0-9]{1,3})?'; then
      case $a in */*) ranges="$ranges $a" ;; *) ranges="$ranges $a/128" ;; esac
    elif printf '%s\n' "$a" | grep -Eqx "\\.$HOST_RE"; then
      names="$names ${a#.} *$a"
    elif printf '%s\n' "$a" | grep -Eqx "$HOST_RE"; then
      names="$names $a"
    else
      die "PIPELOCK_ALLOW_PRIVATE entries are lower-case host names, .domain suffixes, IP addresses or CIDR ranges; not '$a'"
    fi
    n=$((n + 1))
  done
  [ "$n" -le "$MAX_ALLOW" ] || die "PIPELOCK_ALLOW_PRIVATE has more than $MAX_ALLOW entries"
fi

# LOLLO_DENY_HOSTS: every stack's Lettuce and lollo hosts and the Access team
# domain, comma-separated host names, from lolloctl (deny_hosts). Refused
# whole when one entry is not a host name, so a bad value never half-applies.
deny=${LOLLO_DENY_HOSTS:-}
hosts=""
n=0
if [ -n "$deny" ]; then
  case $deny in ,* | *, | *,,*) die "LOLLO_DENY_HOSTS has an empty entry" ;; esac
  for h in $(printf '%s' "$deny" | tr ',' ' '); do
    printf '%s\n' "$h" | grep -Eqx '[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+' ||
      die "LOLLO_DENY_HOSTS must be comma-separated lower-case host names; not '$h'"
    n=$((n + 1))
    hosts="$hosts $h"
  done
  [ "$n" -le "$MAX_DENY" ] || die "LOLLO_DENY_HOSTS has more than $MAX_DENY hosts"
fi

# Setting a blocklist replaces pipelock's shipped one, so the list written in
# place of the marker is the shipped entries, then the stack's.
grep -qx -- "$MARKER" "$BASE" || die "$BASE has no '$MARKER' line to write the blocklist at"
grep -qx -- "$EXEMPT_MARKER" "$BASE" || die "$BASE has no '$EXEMPT_MARKER' line to write the response exemptions at"
{
  echo '    blocklist:'
  while IFS= read -r h; do
    [ -z "$h" ] || printf '      - "%s"\n' "$h"
  done <"$SHIPPED"
  for h in $hosts; do printf '      - "%s"\n' "$h"; done
} >/tmp/blocklist.yaml
# The agents' named private destinations (a model server, a LAN host) skip the
# prompt-injection scan of what they answer; the browser's role exempts nothing.
# Ranges cannot be exempted: pipelock's list takes hosts.
{
  if [ -n "$names$ranges" ]; then
    echo '  exempt_domains:'
    for h in $names; do printf '    - "%s"\n' "$h"; done
    for r in $ranges; do
      case $r in */32 | */128) printf '    - "%s"\n' "${r%/*}" ;; esac
    done
  fi
} >/tmp/exempt.yaml
awk -v marker="$MARKER" -v list=/tmp/blocklist.yaml -v exempt_marker="$EXEMPT_MARKER" -v exempt=/tmp/exempt.yaml '
  $0 == marker { while ((getline line < list) > 0) print line; next }
  $0 == exempt_marker { while ((getline line < exempt) > 0) print line; next }
  { print }' "$BASE" >"$CONFIG"
rm -f /tmp/blocklist.yaml /tmp/exempt.yaml
# The agents' private destinations, as top-level keys after everything else;
# the shipped config sets neither.
{
  if [ -n "$names" ]; then
    printf '\ntrusted_domains:\n'
    for h in $names; do printf '  - "%s"\n' "$h"; done
  fi
  if [ -n "$ranges" ]; then
    printf '\nssrf:\n  ip_allowlist:\n'
    for r in $ranges; do printf '    - "%s"\n' "$r"; done
  fi
} >>"$CONFIG"
pipelock check --config "$CONFIG" >/dev/null ||
  die "the config with the stack's lists does not load (pipelock check --config $CONFIG)"

mkdir -p /data/keys /data/evidence
if [ ! -e "$KEY" ]; then
  pipelock signing key generate --purpose receipt-signing --out "$KEY"
fi
# The public half, for `pipelock verify-receipt --key`. Derived, so rewriting
# it is harmless and repairs a missing or stale copy.
pipelock signing pubkey --key-file "$KEY" --out "$KEY.pub" >/dev/null

# Pipelock's DLP refuses a URL that carries a value of its own environment, so
# the lists, now in the config, leave it: a request to host.docker.internal
# would otherwise be taken for a leak of PIPELOCK_ALLOW_PRIVATE.
unset PIPELOCK_ALLOW_PRIVATE LOLLO_DENY_HOSTS
exec pipelock run --config "$CONFIG" --listen 0.0.0.0:8888 "$@"
