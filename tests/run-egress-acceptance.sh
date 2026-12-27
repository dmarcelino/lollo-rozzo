#!/usr/bin/env bash
# The agents' way out with the lollo-pipelock profile (agents-leave-only-through-pipelock),
# against the real pipelock image and upstream's app-server and BFF images, on
# internal Docker networks only, so it needs Docker but not the internet once
# the images are there (it pulls upstream's two images, unless APP_IMAGE and
# BFF_IMAGE name local ones).
#
#   agents  internal: the stand-in app-server (the app-server image, idle, with
#           compose/pipelock-proxy.yml's proxy settings and SSH drop-in), the
#           stand-in BFF (the BFF image) and lollo-pipelock, as networks.yml and
#           pipelock-proxy.yml wire them: their only way out is pipelock
#   out     internal, on a 198.18.x.0/24 subnet (benchmarking addresses, never
#           routed on the internet), which pipelock counts as public: a witness
#           that logs every HTTP, HTTPS and SSH connection, and a DNS witness
#           that logs every query
#   lan     internal, on Docker's private addresses: two SSH and HTTP
#           witnesses, one listed in PIPELOCK_ALLOW_PRIVATE (as lolloctl lists
#           PIPELOCK_DIRECT), one not; pipelock maps host.docker.internal to the
#           unlisted one, as host-gateway would map it to the host
#
# Checks: a process that unsets the proxy, or connects to an address or a DNS
# server directly, reaches nothing and gets no external answer; proxied HTTP and
# HTTPS reach the witness through pipelock; SSH through the drop-in reaches the
# listed LAN witness and is refused (proxy error 403) for the unlisted one, and
# skipping the drop-in reaches nothing; host.docker.internal is allowed by
# default; the BFF's Bun fetch and web-push go through pipelock; pipelock logs
# each tunnel's byte count. Then a real `docker compose config` of this repo's
# overlays, over a stand-in of upstream's services, for the four combinations of
# lollo-pipelock and lollo-doc-tools: the app-server's networks, the drop-in on
# the app-server and the BFF, both networks internal, the two pipelocks' roles.
# Containers, networks and volumes are named lollo-egress-acc-<pid>-* and
# removed on exit; KEEP=1 keeps them.
#   tests/run-egress-acceptance.sh
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
REF=$(sed -n 's/^LETTUCE_REF=//p' "$ROOT/config.env.example")
APP_IMAGE=${APP_IMAGE:-ghcr.io/dmarchevsky/lettuce-app-server:$REF}
BFF_IMAGE=${BFF_IMAGE:-ghcr.io/dmarchevsky/lettuce-bff:$REF}
PIPELOCK=lollo-pipelock:egress-acceptance
id=lollo-egress-acc-$$
# An explicit template, so TMPDIR is honoured on macOS too (Colima sees only the home folder).
tmp=$(mktemp -d "${TMPDIR:-/tmp}/lollo-egress-acc.XXXXXX")

containers=() networks=()
# shellcheck disable=SC2329 # cleanup is called by the trap
cleanup() {
  if [[ ${KEEP:-} == 1 ]]; then
    echo "KEEP=1: left $id-* running" >&2
    return 0
  fi
  ((${#containers[@]})) && docker rm -f "${containers[@]}" >/dev/null 2>&1
  ((${#networks[@]})) && docker network rm "${networks[@]}" >/dev/null 2>&1
  rm -rf "$tmp"
  return 0
}
trap cleanup EXIT

failed=0
ok() { printf 'ok    %s\n' "$1"; }
fail() {
  printf 'FAIL  %s\n' "$1"
  [[ -z ${2:-} ]] || printf '    %s\n' "${2:0:600}"
  failed=1
}
# has NAME OUTPUT PATTERN... -> every grep -E PATTERN matches OUTPUT
has() {
  local name=$1 out=$2 p
  shift 2
  for p in "$@"; do grep -qE -- "$p" <<<"$out" || { fail "$name: no match for $p" "$out"; return 0; }; done
  ok "$name"
}
# none NAME OUTPUT -> OUTPUT is empty
none() { if [[ -z $2 ]]; then ok "$1"; else fail "$1" "$2"; fi; }
ip_of() { docker inspect -f "{{(index .NetworkSettings.Networks \"$2\").IPAddress}}" "$1"; }
hits() { docker logs "$id-$1" 2>&1 | grep WITNESS-HIT || true; }

docker build -q -t "$PIPELOCK" "$ROOT/pipelock" >/dev/null
for img in "$APP_IMAGE" "$BFF_IMAGE"; do
  docker image inspect "$img" >/dev/null 2>&1 || docker pull -q "$img" >/dev/null
done

# The witnesses: python from the app-server image. NAME PORTS: http and https
# (a self-signed certificate) answer 200, ssh sends a banner and closes, dns
# reads one datagram; every connection is logged as WITNESS-HIT.
cat >"$tmp/witness.py" <<'EOF'
import http.server, socket, socketserver, ssl, subprocess, sys, threading

name, ports = sys.argv[1], sys.argv[2].split(",")


def log(*a):
    print("WITNESS-HIT", name, *a, flush=True)


class Handler(http.server.BaseHTTPRequestHandler):
    def answer(self):
        log(self.command, self.path, "from", self.client_address[0])
        body = b"witness ok\n"
        self.send_response(200)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = answer

    def log_message(self, *a):
        pass


def web(port, tls):
    server = socketserver.ThreadingTCPServer(("0.0.0.0", port), Handler)
    if tls:
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj",
                        "/CN=witness.example.test", "-keyout", "/tmp/k.pem", "-out", "/tmp/c.pem"],
                       check=True, capture_output=True)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain("/tmp/c.pem", "/tmp/k.pem")
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
    server.serve_forever()


def ssh(port):
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", port))
    s.listen()
    while True:
        c, a = s.accept()
        log("ssh from", a[0])
        c.sendall(b"SSH-2.0-witness\r\n")
        c.settimeout(2)
        try:
            c.recv(256)
        except OSError:
            pass
        c.close()


def dns(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", port))
    while True:
        _, a = s.recvfrom(512)
        log("dns from", a[0])


kinds = {"http": lambda: web(80, False), "https": lambda: web(443, True), "ssh": lambda: ssh(22),
         "dns": lambda: dns(53)}
for p in ports:
    threading.Thread(target=kinds[p], daemon=True).start()
print("witness", name, "ready", flush=True)
threading.Event().wait()
EOF

net() { # net NAME [ARGS...] -> an internal network $id-NAME
  local n=$id-$1
  shift
  docker network create --internal "$@" "$n" >/dev/null && networks+=("$n")
}
net agents
net lan
for _ in $(seq 20); do
  subnet=198.18.$((RANDOM % 256)).0/24
  net out --subnet "$subnet" 2>/dev/null && break
done
[[ ${networks[*]} == *"$id-out"* ]] || { echo "could not create the witness network" >&2; exit 1; }

# witness NAME NETWORK PORTS ALIAS... -> a running witness container $id-NAME
witness() {
  local name=$1 network=$2 ports=$3 a aliases=()
  shift 3
  for a in "$@"; do aliases+=(--network-alias "$a"); done
  containers+=("$id-$name")
  docker create --name "$id-$name" --network "$id-$network" "${aliases[@]}" --entrypoint python3 \
    "$APP_IMAGE" /witness.py "$name" "$ports" >/dev/null
  docker cp "$tmp/witness.py" "$id-$name:/witness.py" >/dev/null
  docker start "$id-$name" >/dev/null
}
witness web out http,https,ssh witness.example.test
witness dns out dns
witness lan-listed lan http,ssh build.lan.test
witness lan-other lan http,ssh other.lan.test
for w in web dns lan-listed lan-other; do
  for _ in $(seq 30); do docker logs "$id-$w" 2>&1 | grep -q ready && break; sleep 1; done
done
WEB_IP=$(ip_of "$id-web" "$id-out")
DNS_IP=$(ip_of "$id-dns" "$id-out")
OTHER_IP=$(ip_of "$id-lan-other" "$id-lan")

# lollo-pipelock as compose/pipelock.yml wires it: its way out (here `out` and
# `lan`), and `agents` under its name; host.docker.internal maps to a LAN witness.
containers+=("$id-pipelock")
docker create --name "$id-pipelock" --network "$id-out" --read-only --tmpfs /tmp --tmpfs /data:uid=65532,gid=65532 \
  --cap-drop ALL --security-opt no-new-privileges:true --add-host "host.docker.internal:$OTHER_IP" \
  -e PIPELOCK_ROLE=agents -e PIPELOCK_ALLOW_PRIVATE=host.docker.internal,build.lan.test "$PIPELOCK" >/dev/null
docker network connect --alias lollo-pipelock "$id-agents" "$id-pipelock"
docker network connect "$id-lan" "$id-pipelock"
docker start "$id-pipelock" >/dev/null
PL_OUT=$(ip_of "$id-pipelock" "$id-out")
PL_LAN=$(ip_of "$id-pipelock" "$id-lan")

# The proxy settings compose/pipelock-proxy.yml gives the app-server and the BFF.
np=localhost,127.0.0.1,::1,lollo-pipelock,lollo-vault,lollo-gmail-triggers,lollo-news-radar,lollo-browser,lollo-mini-apps,landing,searxng,ddg-mcp,google-mcp,gotenberg
proxy=(-e HTTPS_PROXY=http://lollo-pipelock:8888 -e HTTP_PROXY=http://lollo-pipelock:8888
  -e https_proxy=http://lollo-pipelock:8888 -e http_proxy=http://lollo-pipelock:8888 -e "NO_PROXY=$np" -e "no_proxy=$np")
# The drop-in's content, as the overlay writes it.
awk '/^    content: \|$/ { on = 1; next } on && /^      / { sub(/^      /, ""); print; next } on { exit }' \
  "$ROOT/compose/pipelock-proxy.yml" >"$tmp/lollo-egress.conf"
grep -q 'ProxyCommand nc -X connect -x lollo-pipelock:8888 %h %p' "$tmp/lollo-egress.conf" ||
  { echo "could not read the SSH drop-in from compose/pipelock-proxy.yml" >&2; exit 1; }

# The stand-in app-server: upstream's image, idle, on `agents` only, with the
# DNS witness as the resolver Docker's own would forward outside names to.
containers+=("$id-agent")
docker create --name "$id-agent" --network "$id-agents" --dns "$DNS_IP" --cap-drop NET_RAW "${proxy[@]}" \
  -e NODE_USE_ENV_PROXY=1 --entrypoint sleep "$APP_IMAGE" infinity >/dev/null
docker cp "$tmp/lollo-egress.conf" "$id-agent:/etc/ssh/ssh_config.d/lollo-egress.conf" >/dev/null
docker start "$id-agent" >/dev/null
# As Compose copies a configs entry in: root's, read-only (ssh refuses a system
# file someone else owns or can write).
docker exec -u 0 "$id-agent" sh -c 'chown 0:0 /etc/ssh/ssh_config.d/lollo-egress.conf && chmod 0444 /etc/ssh/ssh_config.d/lollo-egress.conf'
agent() { docker exec "$id-agent" sh -c "$1" 2>&1 || true; }

for _ in $(seq 30); do
  [[ $(agent 'curl -s -o /dev/null -w "%{http_code}" http://lollo-pipelock:8888/health') == 200 ]] && break
  sleep 1
done
echo "up: pipelock $PL_OUT (out) $PL_LAN (lan), witness $WEB_IP, dns $DNS_IP"

# 1. Around the proxy: nothing.
out=$(agent 'env -u HTTPS_PROXY -u https_proxy -u HTTP_PROXY -u http_proxy curl -sS -m 5 http://witness.example.test/direct-name; echo "rc=$?"')
has "unset proxy: a name outside the stack does not resolve" "$out" 'rc=[1-9]'
out=$(agent "env -u HTTPS_PROXY -u https_proxy -u HTTP_PROXY -u http_proxy curl -sS -m 5 http://$WEB_IP/direct-address; echo rc=\$?")
has "unset proxy: an address outside the stack is unreachable" "$out" 'rc=[1-9]'
out=$(agent "python3 -c 'import socket; s=socket.socket(); s.settimeout(5); s.connect((\"$WEB_IP\", 22))'; echo rc=\$?")
has "raw TCP to an outside address fails" "$out" 'rc=[1-9]'
out=$(agent 'getent hosts exfil.example.org; echo "rc=$?"; python3 -c "import socket; print(socket.getaddrinfo(\"a.exfil.example.org\", 443))"; echo "rc=$?"')
has "an outside name gets no DNS answer" "$out" 'rc=2' 'rc=1'
agent "python3 -c 'import socket; s=socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.sendto(b\"x\", (\"$DNS_IP\", 53))'" >/dev/null
sleep 2
none "no packet reached the outside witnesses" "$(hits web | grep direct || true)$(hits web | grep ssh || true)"
none "no DNS query reached the DNS witness" "$(hits dns)"

# 2. Through the proxy: the witness, from pipelock's address.
has "proxied HTTP reaches the witness" "$(agent 'curl -sS -m 10 http://witness.example.test/proxied-http')" 'witness ok'
has "proxied HTTPS reaches the witness" "$(agent 'curl -sS -k -m 10 https://witness.example.test/proxied-https')" 'witness ok'
has "the witness saw pipelock, not the app-server" "$(hits web | grep proxied)" "proxied-http from $PL_OUT" "proxied-https from $PL_OUT"

# 3. SSH through the drop-in.
# The witnesses only send a banner and close, and pipelock keeps the client's
# half of the tunnel open until the client closes it, so each ssh gets a
# deadline (a real sshd ends the session itself).
ssh_to() { agent "timeout 20 ssh -o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=8 $* true; echo rc=\$?"; }
out=$(ssh_to x@build.lan.test)
none "ssh: no proxy error for the listed LAN host" "$(grep -i 'proxy error' <<<"$out" || true)"
has "ssh: the listed LAN host saw a connection from pipelock" "$(hits lan-listed)" "ssh from $PL_LAN"
has "ssh: the unlisted LAN host is refused by pipelock" "$(ssh_to x@other.lan.test)" 'Proxy error' '403'
none "ssh: the unlisted LAN host saw nothing" "$(hits lan-other | grep ssh || true)"
out=$(ssh_to -o ProxyCommand=none x@witness.example.test)
has "ssh: skipping the drop-in fails" "$out" 'rc=[1-9]'
none "ssh: skipping the drop-in reached nothing" "$(hits web | grep ssh || true)"
has "host.docker.internal is allowed by default" "$(agent 'curl -sS -m 10 http://host.docker.internal/hdi')" 'witness ok'
for _ in $(seq 10); do
  tunnel=$(docker logs "$id-pipelock" 2>&1 | grep '"event":"tunnel_close"' | grep '"target":"build.lan.test:22"' || true)
  [[ -z $tunnel ]] || break
  sleep 1
done
has "pipelock logs the SSH tunnel with its byte count" "$tunnel" '"total_bytes":[1-9]'

# 4. The BFF's own calls: Bun's fetch and web-push follow the variables.
containers+=("$id-bff")
docker run -d --name "$id-bff" --network "$id-agents" --dns "$DNS_IP" "${proxy[@]}" -e NODE_TLS_REJECT_UNAUTHORIZED=0 \
  --entrypoint sleep "$BFF_IMAGE" infinity >/dev/null
out=$(docker exec -w /app "$id-bff" bun -e '
const t = async (n, p) => { try { console.log(n, await p) } catch (e) { console.log(n, "ERR", e.code || e.message) } };
await t("fetch", fetch("http://witness.example.test/bff-fetch").then(r => r.status));
const webpush = require("web-push");
const k = webpush.generateVAPIDKeys();
webpush.setVapidDetails("mailto:alfred@example.com", k.publicKey, k.privateKey);
const sub = { endpoint: "https://witness.example.test/bff-push", keys: { p256dh: "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM", auth: "tBHItJI5svbpez7KI4CCXg" } };
await t("web-push", webpush.sendNotification(sub, "x").then(r => r.statusCode));
' 2>&1 || true)
has "the BFF's fetch and web-push answer" "$out" '^fetch 200' '^web-push 20[01]'
has "the BFF's calls reached the witness through pipelock" "$(hits web | grep bff-)" \
  "bff-fetch from $PL_OUT" "bff-push from $PL_OUT"

# 5. The overlays, rendered for real over a stand-in of upstream's services.
mkdir -p "$tmp/up/docker"
cat >"$tmp/up/docker/compose.yml" <<'EOF'
services:
  app-server: {image: x, healthcheck: {test: [CMD, app-check], interval: 10s, timeout: 3s, retries: 5}}
  bff: {image: x, network_mode: "service:app-server", healthcheck: {test: [CMD, bff-check], interval: 15s, timeout: 5s}}
  channel-gateway: {image: x, network_mode: "service:app-server", profiles: [telegram]}
  cloudflared: {image: x}
  searxng: {image: x}
  ddg-mcp: {image: x}
  google-mcp: {image: x}
EOF
# render PROFILES -> the merged config, with the files and order compose_env uses
render() {
  local p=$1 extra=()
  has_p() { [[ ",$p," == *",$1,"* ]]; }
  has_p lollo-pipelock && extra+=(-f "$ROOT/compose/pipelock-proxy.yml")
  has_p lollo-doc-tools && extra+=(-f "$ROOT/compose/doc-tools.yml")
  printf 'COMPOSE_PROFILES=%s\nLETTA_STATE_DIR=/srv/alfred/state\n' "$p" >"$tmp/stack.env"
  env -i PATH="$PATH" HOME="$HOME" ${DOCKER_HOST:+DOCKER_HOST="$DOCKER_HOST"} LOLLO_HOME="$ROOT" APP_SERVER_IMAGE=x \
    LOLLO_DENY_HOSTS=alfred-lollo.example.test PIPELOCK_ALLOW_PRIVATE=host.docker.internal \
    DOC_TOOLS_NETWORK=lollo-doc-tools-alfred DOC_TOOLS_VOLUME=lollo-doc-tools-x \
    docker compose -p lollo-alfred --project-directory "$tmp/up/docker" -f "$tmp/up/docker/compose.yml" \
    -f "$ROOT/compose/hardening.yml" -f "$ROOT/compose/multi.yml" -f "$ROOT/compose/networks.yml" \
    -f "$ROOT/compose/vault.yml" -f "$ROOT/compose/gmail-triggers.yml" -f "$ROOT/compose/news-radar.yml" \
    -f "$ROOT/compose/mini-apps.yml" \
    -f "$ROOT/compose/pipelock.yml" -f "$ROOT/compose/code-server.yml" -f "$ROOT/compose/outlook.yml" -f "$ROOT/compose/browser.yml" \
    -f "$ROOT/compose/notifications.yml" -f "$ROOT/compose/mail-screen.yml" -f "$ROOT/compose/landing.yml" \
    -f "$ROOT/compose/healthchecks.yml" "${extra[@]}" \
    --env-file "$tmp/stack.env" config --format json 2>/dev/null
}
base=cloudflared,lollo-vault,lollo-news-radar,lollo-mini-apps,lollo-browser
for combo in "lollo-pipelock" "lollo-pipelock,lollo-doc-tools" "" "lollo-doc-tools"; do
  r=$(render "$base${combo:+,$combo}") || { fail "render: $base,$combo"; continue; }
  case $combo in
    lollo-pipelock) want='["agents","lettuce-ingress"]' ;;
    lollo-pipelock,lollo-doc-tools) want='["agents","doc-tools","lettuce-ingress"]' ;;
    lollo-doc-tools) want='["agents","default","doc-tools","lettuce-ingress"]' ;;
    *) want='["agents","default","lettuce-ingress"]' ;;
  esac
  got=$(jq -c '.services["app-server"].networks | keys' <<<"$r")
  if [[ $got == "$want" ]]; then ok "render (${combo:-neither}): the app-server's networks are $want"
  else fail "render (${combo:-neither}): the app-server's networks are $want" "$got"; fi
  has "render (${combo:-neither}): agents and lettuce-ingress are internal, browser too" \
    "$(jq -c '[.networks.agents.internal, .networks["lettuce-ingress"].internal, .networks.browser.internal]' <<<"$r")" \
    '^\[true,true,true\]$'
  has "render (${combo:-neither}): the agents network holds the services agents call" \
    "$(jq -c '[.services | to_entries[] | select(.value.networks // {} | has("agents")) | .key] | sort' <<<"$r")" \
    '"lollo-browser"' '"lollo-mini-apps"' '"lollo-news-radar"' '"lollo-vault"'
  has "render (${combo:-neither}): the browser's pipelock is in its role, with no private destination" \
    "$(jq -c '.services["lollo-browser-pipelock"] | [.environment.PIPELOCK_ROLE, (.environment | has("PIPELOCK_ALLOW_PRIVATE")), (.networks | keys)]' <<<"$r")" \
    '^\["browser",false,\["browser","default"\]\]$'
  has "render (${combo:-neither}): health checks run rarely, and upstream's keep their own command" \
    "$(jq -c '.services | [.["app-server"], .bff, .["lollo-vault"]] | map(.healthcheck | [.test, .interval, .timeout, .retries, .start_period, .start_interval])' <<<"$r")" \
    '^\[\[\["CMD","app-check"\],"1m0s","3s",2,"1m0s","2s"\],\[\["CMD","bff-check"\],"5m0s","5s",null,"1m0s","2s"\],\[null,"5m0s",null,null,"1m0s","2s"\]\]$'
  if [[ $combo == lollo-pipelock* ]]; then
    has "render ($combo): lollo-pipelock is the agents' instance, without the browser's deny list" \
      "$(jq -c '.services["lollo-pipelock"] | [.environment.PIPELOCK_ROLE, (.networks | keys), (.environment | has("LOLLO_DENY_HOSTS"))]' <<<"$r")" \
      '^\["agents",\["agents","default"\],false\]$'
    has "render ($combo): the SSH drop-in is on the app-server and the BFF" \
      "$(jq -r '[.services["app-server"], .services.bff] | map(.configs[0].target) | join(" ")' <<<"$r")
$(jq -r '.configs["lollo-egress-ssh"].content' <<<"$r")" \
      '^/etc/ssh/ssh_config.d/lollo-egress.conf /etc/ssh/ssh_config.d/lollo-egress.conf$' \
      '^  ProxyCommand nc -X connect -x lollo-pipelock:8888 %h %p$'
    has "render ($combo): the BFF has the proxy" "$(jq -r '.services.bff.environment.HTTPS_PROXY' <<<"$r")" \
      '^http://lollo-pipelock:8888$'
  else
    none "render (${combo:-neither}): no proxy and no drop-in without the profile" \
      "$(jq -r '[.services["app-server"].environment.HTTPS_PROXY // empty, (.configs // {} | keys[])] | join(" ")' <<<"$r")"
  fi
done

exit "$failed"
