#!/usr/bin/env bash
# Tests for the sign-in browser image (outlook/signin/). Builds its `test` stage
# and runs each case as its own container, with the hardening compose/outlook.yml
# gives it (read-only root, /tmp on tmpfs, every capability dropped,
# no-new-privileges, browser/engine/seccomp.json) and no network:
#   1. with seccomp.json: becomes healthy with no Chromium, passes
#      tests/test_image.py through `docker exec` (secret, one connection, sandbox,
#      user agent, a token captured from a page and its service worker, the caps,
#      Chromium and its profile gone after each connection), and stays under
#      50 MiB while idle;
#   2. with Docker's default seccomp profile: exits 3, "Chromium's sandbox failed";
#   3. with --no-sandbox as an argument or in the environment, any argument,
#      without a usable secret or proxy: exits 2 before Chromium starts.
# Needs Docker on Linux with unprivileged user namespaces (outlook/signin/README.md).
# Containers are named lollo-outlook-signin-test-<pid>-<case> and removed on exit.
#   outlook/signin/tests/run.sh
set -euo pipefail
SIGNIN=$(cd "$(dirname "$0")/.." && pwd)
SECCOMP=$(cd "$SIGNIN/../../browser/engine" && pwd)/seccomp.json
image=lollo-outlook-signin:test
prefix=lollo-outlook-signin-test-$$

docker build -q --target test -t "$image" "$SIGNIN" >/dev/null

# The secret reaches containers as `-e NAME`, never in an argument.
OUTLOOK_SIGNIN_SECRET=$(head -c 33 /dev/urandom | base64 | tr '+/' '-_')
export OUTLOOK_SIGNIN_SECRET
# The test's own proxy, on loopback in the container (tests/test_image.py).
hardened=(--network none --read-only --tmpfs /tmp --cap-drop ALL
  --security-opt no-new-privileges:true --memory 1g --pids-limit 256 --shm-size 256m
  -e OUTLOOK_SIGNIN_SECRET -e OUTLOOK_SIGNIN_PROXY=http://127.0.0.1:8888)
seccomp=(--security-opt "seccomp=$SECCOMP")

names=()
# shellcheck disable=SC2329 # cleanup is called by the trap
cleanup() {
  ((${#names[@]})) && docker rm -f "${names[@]}" >/dev/null 2>&1
  return 0
}
trap cleanup EXIT

failed=0
ok() { echo "ok - $1"; }
not_ok() {
  echo "not ok - $1" >&2
  failed=1
}

# expect_exit CASE CODE TEXT [docker run args...] -- [container args...]:
# runs a container to its end and checks its exit code and that its output
# holds TEXT.
expect_exit() {
  local case=$1 code=$2 text=$3 name=$prefix-$1 out rc args=()
  shift 3
  while (($#)) && [[ $1 != -- ]]; do
    args+=("$1")
    shift
  done
  shift
  names+=("$name")
  rc=0
  out=$(docker run --name "$name" "${args[@]}" "$image" "$@" 2>&1) || rc=$?
  if [[ $rc == "$code" && $out == *"$text"* ]]; then
    ok "$case: exits $code ($text)"
  else
    not_ok "$case: wanted exit $code and \"$text\", got exit $rc"
    printf '%s\n' "$out" | tail -20 >&2
  fi
  docker rm -f "$name" >/dev/null 2>&1 || true
}

# idle_mib NAME: the container's memory use in MiB.
idle_mib() {
  docker stats --no-stream --format '{{.MemUsage}}' "$1" | awk '{
    v = $1; u = v; sub(/[0-9.]+/, "", u); sub(/[A-Za-z]+/, "", v)
    if (u == "GiB") v *= 1024; else if (u == "KiB") v /= 1024; else if (u == "B") v /= 1048576
    printf "%d", v }'
}

# 1. The supervisor as the stack runs it.
name=$prefix-sandbox
names+=("$name")
docker run -d --name "$name" "${hardened[@]}" "${seccomp[@]}" "$image" >/dev/null
health=starting
for _ in $(seq 60); do
  health=$(docker inspect -f '{{if .State.Running}}{{.State.Health.Status}}{{else}}exited{{end}}' "$name")
  [[ $health == starting ]] || break
  sleep 1
done
if [[ $health == healthy ]]; then
  ok "sandbox: healthy once the supervisor answers"
  mib=$(idle_mib "$name")
  if ((mib < 50)); then ok "sandbox: ${mib} MiB while idle"; else not_ok "sandbox: ${mib} MiB while idle, wanted under 50"; fi
  if docker exec "$name" python -m pytest -q -p no:cacheprovider /opt/signin/tests; then
    ok "sandbox: tests/test_image.py"
  else
    not_ok "sandbox: tests/test_image.py"
  fi
  if docker logs "$name" 2>&1 | grep -qF -- "$OUTLOOK_SIGNIN_SECRET"; then
    not_ok "sandbox: the secret is in the logs"
  else
    ok "sandbox: the secret is not in the logs"
  fi
else
  not_ok "sandbox: not healthy ($health)"
  docker logs "$name" 2>&1 | tail -30 >&2
fi
docker rm -f "$name" >/dev/null 2>&1 || true

# 2. Docker's default seccomp profile refuses the namespaces the sandbox needs.
expect_exit default-seccomp 3 "lollo-outlook-signin: Chromium's sandbox failed" "${hardened[@]}" --

# 3. Refusals before Chromium starts.
expect_exit arg-no-sandbox 2 "refusing to start" "${hardened[@]}" "${seccomp[@]}" -- --no-sandbox
expect_exit arg-setuid 2 "refusing to start" "${hardened[@]}" "${seccomp[@]}" -- --disable-setuid-sandbox
expect_exit arg-other 2 "takes no arguments" "${hardened[@]}" "${seccomp[@]}" -- --remote-debugging-port=9222
expect_exit env-flags 2 "CHROMIUM_FLAGS would turn off" "${hardened[@]}" "${seccomp[@]}" -e CHROMIUM_FLAGS=--no-sandbox --
expect_exit env-name 2 "NO_SANDBOX would turn off" "${hardened[@]}" "${seccomp[@]}" -e NO_SANDBOX=1 --
expect_exit short-secret 2 "OUTLOOK_SIGNIN_SECRET must be" "${hardened[@]}" "${seccomp[@]}" -e OUTLOOK_SIGNIN_SECRET=short --
expect_exit bad-proxy 2 "OUTLOOK_SIGNIN_PROXY must be" "${hardened[@]}" "${seccomp[@]}" -e OUTLOOK_SIGNIN_PROXY=socks5://x:1 --

exit "$failed"
