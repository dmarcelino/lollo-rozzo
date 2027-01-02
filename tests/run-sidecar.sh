#!/usr/bin/env bash
# Tests for a sidecar image (landing/, vault/, gmail-triggers/, news-radar/, code-server/,
# outlook/, browser/, notifications/, mini-apps/, mail-screen/) or the document tools (doc-tools/). They run in a container built from the image's
# `test` stage, so the host needs only Docker.
# agent-skills/ is mounted for the vault's helper tests (vault-run, vault-fill,
# vault-wait), the browser's (browser-screenshot) and Outlook's (sharepoint-save), and agent-skills/mini-apps/
# for Mini Apps' check that the skill's example gives no save warnings. For landing,
# the lollo executor's tests (landing/executor/) also run in a Node image,
# unless pytest arguments narrow the run. Node 22's --test takes files or globs, not a
# directory; the quoted glob is expanded by node inside the container. For
# notifications, its service worker's tests (notifications/tests/*.test.mjs) also
# run in that Node image, unless pytest arguments narrow the run; and so do
# Outlook's tests of its page's scripts (outlook/tests/*.test.mjs) and
# Mini Apps' shell, SDK and check-app.mjs tests (mini-apps/tests/*.test.mjs, with the skill's folder). For
# code-server (the gate), the editor image's own tests also run, unless pytest
# arguments narrow the run; its first build downloads code-server. For
# doc-tools, the whole tree is built too, unless pytest arguments narrow the
# run: that downloads OfficeAgent for this host's architecture and checks it
# against OFFICEAGENT_SHA256_AMD64 or OFFICEAGENT_SHA256_ARM64, and its launcher
# must then start, and compare accented text rightly, in an image without ICU. For browser, the
# pytest image is the service's (browser/service/), and the engine's own script,
# browser/engine/tests/run.sh, also runs, unless pytest arguments narrow the run;
# it needs Docker on Linux with unprivileged user namespaces (browser/README.md).
# For outlook, the sign-in browser's image script, outlook/signin/tests/run.sh,
# also runs, unless pytest arguments narrow the run; it needs the same. Then
# outlook/tests/memory_downloads.py runs too: ten SharePoint downloads at once, in a
# container with the service's own memory limit (compose/outlook.yml).
# Outlook's pytest runs in four processes (pytest-xdist); `-n 0` after the folder's
# name gives one, for a debugger or to compare.
#   tests/run-sidecar.sh <dir> [pytest args...]
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
NODE_IMAGE=node:22.23.5-slim

dir=${1:-}
# The pytest image's build context: the folder, but the browser's service.
context=$ROOT/$dir
[[ $dir != browser ]] || context=$ROOT/browser/service
if [[ ! $dir =~ ^[a-z][a-z0-9-]*$ || ! -f $context/Dockerfile ]]; then
  echo "usage: tests/run-sidecar.sh <dir> [pytest args...]   (dir: landing, vault, gmail-triggers, news-radar, code-server, outlook, doc-tools, browser, notifications, mini-apps, mail-screen)" >&2
  exit 2
fi
shift

image=lollo-$dir:test
docker build -q --target test --build-context "lollo-common=$ROOT/lollo-common" \
  -t "$image" "$context" >/dev/null

mounts=()
if [[ $dir == vault || $dir == browser || $dir == outlook ]]; then
  mounts+=(-v "$ROOT/agent-skills:/agent-skills:ro")
fi
if [[ $dir == mini-apps ]]; then
  mounts+=(-v "$ROOT/agent-skills/mini-apps:/agent-skills/mini-apps:ro")
fi
# Before the caller's arguments, so that a later -n wins.
parallel=()
[[ $dir != outlook ]] || parallel=(-n 4 --dist worksteal)
docker run --rm --network none "${mounts[@]}" "$image" python -m pytest -q -p no:cacheprovider "${parallel[@]}" "$@"

if [[ $dir == landing && $# -eq 0 ]]; then
  docker run --rm --network none -v "$ROOT/landing/executor:/executor:ro" \
    "$NODE_IMAGE" node --test '/executor/tests/*.test.mjs'
fi

if [[ $dir == notifications && $# -eq 0 ]]; then
  docker run --rm --network none -v "$ROOT/notifications:/notifications:ro" \
    "$NODE_IMAGE" node --test '/notifications/tests/*.test.mjs'
fi

if [[ $dir == mini-apps && $# -eq 0 ]]; then
  docker run --rm --network none -v "$ROOT/mini-apps:/mini-apps:ro" \
    -v "$ROOT/agent-skills/mini-apps:/agent-skills/mini-apps:ro" \
    "$NODE_IMAGE" node --test '/mini-apps/tests/*.test.mjs'
fi

if [[ $dir == code-server && $# -eq 0 ]]; then
  docker build -q --target test -t lollo-code-server-editor:test "$ROOT/code-server/editor" >/dev/null
  docker run --rm --network none lollo-code-server-editor:test
fi

if [[ $dir == doc-tools && $# -eq 0 ]]; then
  docker build -q --target assemble --build-context "lollo-common=$ROOT/lollo-common" -t lollo-doc-tools:assemble "$ROOT/doc-tools" >/dev/null
  # OfficeAgent through its launcher, in an image without ICU of its own like the
  # app-server's: .NET exits at start without it, and with its culture data off
  # "é"<"f" is false. Stdin stays open until the second reply, since it stops at
  # the end of its input.
  # shellcheck disable=SC2016 # expanded by sh in the container
  reply=$(docker run --rm -i --network none -w /work/agent-test lollo-doc-tools:assemble sh -c '
      if find / -xdev -path /opt/lollo-doc-tools -prune -o -name "libicuuc*" -print | grep -q .; then
        echo "the test image has ICU" >&2; exit 1
      fi
      : >/tmp/reply
      { cat; i=0; until grep -q "\"id\":2" /tmp/reply || [ $i -ge 60 ]; do sleep 1; i=$((i + 1)); done; } |
        timeout 90 /opt/lollo-doc-tools/bin/officeagent >/tmp/reply
      cat /tmp/reply' <<'EOF'
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"test","version":"0"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"create_document","arguments":{"connectionId":"workspace","name":"t.xlsx","planJson":"[{\"op\":\"setCell\",\"target\":{\"sheetId\":1,\"address\":\"A1\"},\"formula\":\"IF(\\\"é\\\"<\\\"f\\\",\\\"in order\\\",\\\"out of order\\\")\"}]"}}}
EOF
  ) || true
  if ! grep -q '"serverInfo"' <<<"$reply" || ! grep -qE 'value[^,]{1,40}in order' <<<"$reply"; then
    echo "OfficeAgent did not start, or compared accented text wrongly, without the image's ICU: ${reply:-no reply}" >&2
    exit 1
  fi
  echo "OfficeAgent starts and sorts accented text without the image's ICU"
fi

if [[ $dir == browser && $# -eq 0 ]]; then
  "$ROOT/browser/engine/tests/run.sh"
fi

if [[ $dir == outlook && $# -eq 0 ]]; then
  docker run --rm --network none -v "$ROOT/outlook:/outlook:ro" \
    "$NODE_IMAGE" node --test '/outlook/tests/*.test.mjs'
  docker run --rm --network none --memory 256m --memory-swap 256m "$image" python -m tests.memory_downloads
  "$ROOT/outlook/signin/tests/run.sh"
fi
