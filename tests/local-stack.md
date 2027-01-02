# Testing a stack locally, without Cloudflare

How a coding agent builds a whole lollo stack on one machine, with no Cloudflare account, and tests a change through the Lettuce UI with a real model answering the agent's turns. The offline suites ([CONTRIBUTING.md](../CONTRIBUTING.md#building-and-testing)) check each piece; this checks them together: the images, the overlays, pipelock, the sidecars, the pages a person uses and an agent using the MCP tools. It adds to those suites and replaces none of them.

Cloudflare's three parts get local stand-ins:

| Cloudflare | Stand-in |
|---|---|
| The API that `lolloctl add` calls | `tests/stubs/curl` and `tests/stubs/dig`, with their canned ids (`acc1`, `zone1`, team `team`, audiences `aud1`, `aud2` and, for Mini Apps' apps host, `aud3`) |
| Access's signing keys (`https://team.cloudflareaccess.com/cdn-cgi/access/certs`) | a small HTTPS server with a test CA's certificate and a test signing key, on the stack's network under that name |
| The edge and tunnel, which add the signed-in person's JWT | Caddy on `127.0.0.1:443`, with the tunnel's routes, adding a JWT signed with the test key |

## Ground rules
- **Use a Docker engine that runs no real stack**, such as a separate VM (a second Colima profile, for example). Building and running a full stack beside live ones has run them out of memory. Set `DOCKER_HOST` for every command, and never switch the default context.
- **Work on a copy** of the repo outside the clone (`$LT/home` below). The steps patch that copy so it trusts the test CA; nothing from it is ever committed.
- **Name the test stack `lollito`** (person `lollito@example.com`), and name the stand-ins after it too (`lollito-access`, `lollito-edge`, volume `lollito-ca`). Real installs often have an `alfred`; another name keeps the Compose project, hosts and volumes clear of a real stack on the same machine, and makes cleanup safe.
- **Secrets move by file only.** The model's API key and the vault passphrase go from a mode-600 file into the form, never on a command line, in chat or in a log. Delete the copies when done.
- **Publish only on loopback** (`-p 127.0.0.1:443:443`). Some VMs forward a port published on all interfaces to the host's LAN.
- Placeholders as everywhere else ([CONTRIBUTING.md](../CONTRIBUTING.md#sensitive-data)): copy nothing from these runs' logs into the repo.

## What you need
- Docker on Linux, or a Linux VM. Everything below runs in containers, because `lolloctl` and `tests/run.sh` need GNU tools (macOS lacks `realpath -m`, for one).
- The `lolloctl` image of a recent release, `ghcr.io/dmarcelino/lolloctl:<version>`: it carries bash, jq, openssl and Docker's CLI with Compose. It runs the copy's `lolloctl`, not the one it ships.
- A tools image with openssl, python3, jq and the CA bundle:
  ```bash
  printf 'FROM debian:bookworm-slim\nRUN apt-get update && apt-get install -y --no-install-recommends openssl python3 ca-certificates jq && rm -rf /var/lib/apt/lists/*\n' \
    | docker build -q -t lollito-tools -
  ```
- An OpenAI-compatible model endpoint, for example a local inference server on the host, and its key in a file.

## Build the stack

### 1. A copy, its data and Lettuce's source
```bash
export LT=$HOME/lollito-test          # any path the Docker VM can see at the same path
mkdir -p "$LT/stub/bin" "$LT/fake" "$LT/ui/shots"
git -C /path/to/clone archive HEAD | (mkdir -p "$LT/home" && tar -x -C "$LT/home")   # or copy a working tree
cp "$LT/home/tests/stubs/curl" "$LT/home/tests/stubs/dig" "$LT/stub/bin/"
D=$LT/home/data; mkdir -p "$D/.secrets" "$D/upstream"
cp "$LT/home/config.env.example" "$D/config.env"; chmod 600 "$D/config.env"
echo fake-token >"$D/.secrets/cloudflare-api-token"; chmod 600 "$D/.secrets/cloudflare-api-token"
```
Edit `$D/config.env` (plain `KEY=value` lines):
- `DOMAIN=lollo.localhost`
- `PROFILES=` the profiles under test, such as `cloudflared,lollo-vault,lollo-pipelock,lollo-news-radar,lollo-browser,lollo-mini-apps`
- `PIPELOCK_HOST=yes` when the model runs on the host (agents then reach `host.docker.internal` through pipelock)
- `PIPELOCK_DIRECT=team.cloudflareaccess.com`: the BFF fetches Access's keys through pipelock, which refuses private addresses, and the stand-in has one.
- `PUSH_CONTACT_EMAIL=lollito@example.com`: `add` refuses an empty one.

The curl stub answers every `curl`, so download Lettuce's source first, with the real curl:
```bash
REF=$(sed -n 's/^LETTUCE_REF=//p' "$D/config.env")
mkdir -p "$D/upstream/$REF" && curl -fsSL "https://github.com/dmarchevsky/lettuce/archive/refs/tags/$REF.tar.gz" \
  | tar -xz -C "$D/upstream/$REF" --strip-components=1
```

### 2. Run `lolloctl` from the copy
A wrapper, `$LT/ctl`, runs the copy's `lolloctl` in the `lolloctl` image, with the stubs first on `PATH` and `$LT` mounted at the same path (lolloctl hands Docker host paths):
```bash
cat >"$LT/ctl" <<EOF
#!/usr/bin/env bash
exec docker run --rm -i -v /var/run/docker.sock:/var/run/docker.sock -v "$LT:$LT" -w "$LT/home" \\
  -e PATH="$LT/stub/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" -e HOME=/root \\
  --entrypoint bash ghcr.io/dmarcelino/lolloctl:<version> "$LT/home/lolloctl" "\$@"
EOF
chmod +x "$LT/ctl"
```
Every Cloudflare call lands in `$LT/stub/calls.log`, and the tunnel's routes are in its `PUT …/configurations` line.

### 3. The stand-in for Access
Run in the tools image (`docker run --rm -v "$LT/fake:/f" -w /f lollito-tools bash gen.sh`). Python 3.13 and later refuse a CA without `keyUsage`, and a leaf without its key identifiers, so all of them are set:
```bash
# gen.sh: a test CA, a server certificate, a signing key and its JWKS, and a CA bundle
set -euo pipefail
printf '[req]\ndistinguished_name=dn\nx509_extensions=v3\nprompt=no\n[dn]\nCN=lollito test CA\n[v3]\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n' >ca.cnf
openssl req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.pem -days 7 -config ca.cnf 2>/dev/null
openssl req -newkey rsa:2048 -nodes -keyout tls.key -out tls.csr -subj /CN=team.cloudflareaccess.com 2>/dev/null
printf 'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\nsubjectAltName=DNS:team.cloudflareaccess.com,DNS:*.lollo.localhost\n' >ext.cnf
openssl x509 -req -in tls.csr -CA ca.pem -CAkey ca.key -CAcreateserial -out tls.pem -days 7 -extfile ext.cnf 2>/dev/null
openssl genrsa -out sign.key 2048 2>/dev/null
python3 - <<'PY'
import base64, json, subprocess
n = bytes.fromhex(subprocess.run(["openssl","rsa","-in","sign.key","-noout","-modulus"],capture_output=True,text=True).stdout.split("=")[1].strip())
b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
json.dump({"keys":[{"kid":"lollito-1","kty":"RSA","alg":"RS256","use":"sig","e":b64((65537).to_bytes(3,"big")),"n":b64(n)}]},open("certs.json","w"))
PY
cat /etc/ssl/certs/ca-certificates.crt ca.pem >bundle.pem
chmod 600 ca.key sign.key; chmod 644 tls.key   # the server container reads tls.key
rm -f tls.csr ext.cnf ca.cnf ca.srl
```
The server, `access.py`:
```python
import http.server, ssl
body = open("/f/certs.json", "rb").read()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] != "/cdn-cgi/access/certs": return self.send_error(404)
        self.send_response(200); self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body))); self.end_headers(); self.wfile.write(body)
srv = http.server.ThreadingHTTPServer(("0.0.0.0", 443), H)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain("/f/tls.pem", "/f/tls.key")
srv.socket = ctx.wrap_socket(srv.socket, server_side=True); srv.serve_forever()
```
And `mint.py AUD EMAIL`, which prints a JWT shaped like Access's:
```python
import base64, json, subprocess, sys, time, uuid
aud, email = sys.argv[1], sys.argv[2]; now = int(time.time())
b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
head = {"alg": "RS256", "kid": "lollito-1", "typ": "JWT"}
claims = {"aud": [aud], "email": email, "iat": now, "nbf": now, "exp": now + 12 * 3600, "type": "app",
          "iss": "https://team.cloudflareaccess.com", "sub": str(uuid.uuid5(uuid.NAMESPACE_URL, email))}
signing = f"{b64(json.dumps(head).encode())}.{b64(json.dumps(claims).encode())}".encode()
sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", "/f/sign.key"], input=signing, capture_output=True, check=True).stdout
print(signing.decode() + "." + b64(sig))
```

### 4. Make the copy trust the test CA
`check_stack` refuses a host mount in a sidecar, so the CA goes in a named volume:
```bash
docker volume create lollito-ca
docker run --rm -v lollito-ca:/ca -v "$LT/fake:/f:ro" lollito-tools cp /f/ca.pem /f/bundle.pem /ca/
```
An overlay in the copy, `$LT/home/compose/zz-localtest.yml`. The BFF (Bun) reads `NODE_EXTRA_CA_CERTS`; the Python sidecars read `SSL_CERT_FILE`, which replaces the system bundle, hence `bundle.pem`:
```yaml
x-ca: &ca
  volumes: ["lollito-ca:/localtest-ca:ro"]
services:
  bff: {<<: *ca, environment: {NODE_EXTRA_CA_CERTS: /localtest-ca/ca.pem}}
  lollo-vault: {<<: *ca, environment: {SSL_CERT_FILE: /localtest-ca/bundle.pem}}
  lollo-news-radar: {<<: *ca, environment: {SSL_CERT_FILE: /localtest-ca/bundle.pem}}
  lollo-browser: {<<: *ca, environment: {SSL_CERT_FILE: /localtest-ca/bundle.pem}}
  lollo-notifications: {<<: *ca, environment: {SSL_CERT_FILE: /localtest-ca/bundle.pem}}
  lollo-mini-apps: {<<: *ca, environment: {SSL_CERT_FILE: /localtest-ca/bundle.pem}}
  landing: {<<: *ca, environment: {SSL_CERT_FILE: /localtest-ca/bundle.pem}}
volumes:
  lollito-ca: {external: true}
```
Keep only the services of the profiles under test: an overlay entry for a service no profile starts still renders. Then two edits to the copy's `lib/common.sh`, never the repo's:
- in `compose_env`, add `-f "$LOLLO_HOME/compose/zz-localtest.yml" \` after the `landing.yml` line;
- in `check_stack`, just before the line that starts `published=$(jq`, drop what the overlay adds so the checks see the stack as a real one:
  ```bash
  rendered=$(jq '.services |= map_values(if .volumes then .volumes |= map(select(.target != "/localtest-ca")) else . end)
    | .services |= map_values(if .environment then .environment |= with_entries(select(.key != "SSL_CERT_FILE" and .key != "NODE_EXTRA_CA_CERTS")) else . end)' <<<"$rendered")
  ```

### 5. Add the stack
```bash
"$LT/ctl" init </dev/null
"$LT/ctl" add lollito lollito@example.com
```
`init` fills `config.env`'s Cloudflare ids from the stubs (`acc1`, `zone1`, team `team`), which `add` needs, and looks up whether Lettuce publishes its images for the engine's platform (only `linux/amd64` today; elsewhere `add` builds them too). `add` makes the canned Cloudflare objects, writes `stacks/lollito/stack.env` (hosts `lollito.lollo.localhost` and `lollito-lollo.lollo.localhost`, and with `lollo-mini-apps` the apps host `lollito-apps.lollo.localhost`, `APPS_HOSTNAME`, whose Access objects are `pol3`, `app3` and `rec3` in `calls.log`) and starts the stack; from a clone it builds the sidecar images first, which takes a while. If it stops on a check, fix the cause and run `"$LT/ctl" up lollito`. `cloudflared` restarting over and over on its fake token is expected. Then start the Access stand-in on the stack's network under Access's name:
```bash
docker run -d --name lollito-access --network lollo-lollito_default --network-alias team.cloudflareaccess.com \
  -v "$LT/fake:/f:ro" lollito-tools python3 -I /f/access.py
```

### 6. The edge
Mint one JWT per Access application (`aud1` for Lettuce, `aud2` for the lollo pages), and with Mini Apps two for its apps host (`aud3`): one for the owner and one for a person to share an app with, whom its open policy lets in:
```bash
JWT1=$(docker run --rm -v "$LT/fake:/f:ro" lollito-tools python3 -I /f/mint.py aud1 lollito@example.com)
JWT2=$(docker run --rm -v "$LT/fake:/f:ro" lollito-tools python3 -I /f/mint.py aud2 lollito@example.com)
JWT3=$(docker run --rm -v "$LT/fake:/f:ro" lollito-tools python3 -I /f/mint.py aud3 lollito@example.com)
JWT3G=$(docker run --rm -v "$LT/fake:/f:ro" lollito-tools python3 -I /f/mint.py aud3 lollito-guest@example.com)
```
Write `$LT/fake/Caddyfile` (mode 600: it holds the tokens) from the tunnel's routes in `calls.log`; with the vault, News Radar, the browser and notifications it is:
```
{
	auto_https off
	admin off
}
https://lollito.lollo.localhost {
	tls /f/tls.pem /f/tls.key
	reverse_proxy http://app-server:8080 {
		header_up Cf-Access-Jwt-Assertion "<JWT1>"
	}
}
https://lollito-lollo.lollo.localhost {
	tls /f/tls.pem /f/tls.key
	route {
		@vault path_regexp ^/vault(/|$)
		reverse_proxy @vault http://lollo-vault:8000 {
			header_up Cf-Access-Jwt-Assertion "<JWT2>"
		}
		# the same block for news-radar, browser and notifications, and with Mini Apps
		# ^/mini-apps(/|$) to http://lollo-mini-apps:8001, its owner pages
		@land path_regexp ^/(assets/[^/]+)?$
		reverse_proxy @land http://landing:8000 {
			header_up Cf-Access-Jwt-Assertion "<JWT2>"
		}
		respond 404
	}
}
https://lollito-apps.lollo.localhost {
	tls /f/tls.pem /f/tls.key
	route {
		@guest {
			path_regexp ^/((a|static)/.*)?$
			header_regexp Cookie lollito-as=guest
		}
		reverse_proxy @guest http://lollo-mini-apps:8000 {
			header_up Cf-Access-Jwt-Assertion "<JWT3G>"
		}
		@apps path_regexp ^/((a|static)/.*)?$
		reverse_proxy @apps http://lollo-mini-apps:8000 {
			header_up Cf-Access-Jwt-Assertion "<JWT3>"
		}
		respond 404
	}
}
```
The apps host's block is there only with Mini Apps. Two ways it differs from Access:
- **Who is signed in.** Access knows the person by its own cookie; the stand-in by a `lollito-as` cookie the test sets (`guest` is `lollito-guest@example.com`, anything else the owner).
- **Which login method.** The stand-in mints the same claims for everyone; whether a real one-time PIN token carries the address in `email` as Google's does is checked only on a real account (Mini Apps lower-cases it either way).
- **Every request is signed in**, the sandboxed app frame's own included. Real Access's cookie is SameSite=Lax, so an app's own requests carry none. The sandbox's checks (no cookie, no `fetch`, no reaching the page around it) stay with the browser check in [mini-apps/README.md](../mini-apps/README.md#browser-check), which models that cookie.
```bash
docker create --name lollito-edge --network lollo-lollito_default -p 127.0.0.1:443:443 \
  -v "$LT/fake:/f:ro" caddy:2-alpine caddy run --config /f/Caddyfile --adapter caddyfile
docker network connect lollo-lollito_lettuce-ingress lollito-edge && docker start lollito-edge
```

### 7. Check it before going on
- `curl --cacert "$LT/fake/ca.pem" --resolve lollito.lollo.localhost:443:127.0.0.1 https://lollito.lollo.localhost/` returns 200, and the same for `https://lollito-lollo.lollo.localhost/vault/` with the headers a browser sends for a typed address (`-H 'Sec-Fetch-Site: none' -H 'Sec-Fetch-Mode: navigate' -H 'Sec-Fetch-Dest: document'`): without them the lollo pages answer 403 and log `reason=fetch`. Run it inside the VM when `127.0.0.1:443` isn't forwarded to where you are.
- `docker logs lollo-lollito-bff-1` says `Signed in lollito@example.com via Cloudflare Access`. If it doesn't, the BFF can't fetch the keys: check `PIPELOCK_DIRECT`, the CA in `NODE_EXTRA_CA_CERTS`, and that `lollito-access` is on `lollo-lollito_default`.
- With Mini Apps, `https://lollito-apps.lollo.localhost/` returns 200 with those headers (its start page) and `/healthz` there 404 (never routed); `docker logs lollo-lollito-lollo-mini-apps-1` has no sign-in error.
- `"$LT/ctl" check lollito` says `ok`, and `"$LT/ctl" audit lollito` has nothing to report.

## Drive the UI
Chromium resolves every `*.localhost` name to loopback and ignores `/etc/hosts`, so run it **in the edge's network namespace**, where loopback port 443 is Caddy. Use the Playwright image, plus its pip package, which the image doesn't include:
```bash
printf 'FROM mcr.microsoft.com/playwright/python:<version>-noble\nRUN pip install --break-system-packages playwright==<version>\n' | docker build -q -t lollito-ui -
cat >"$LT/ui/run.sh" <<EOF
#!/bin/sh
exec docker run --rm --network container:lollito-edge --ipc=host -v "$LT/ui:$LT/ui" -w "$LT/ui" -e SHOTS="$LT/ui/shots" lollito-ui python3 -I "\$@"
EOF
chmod +x "$LT/ui/run.sh"
```
Two small scripts cover nearly everything:
- **A step script**: open the Lettuce host, run actions from its arguments, then screenshot and print the body's text. Useful actions: click by exact text (`get_by_text(t, exact=True)`), click by role and name, click by CSS selector, fill a field, fill a field **from a file** (for keys and passphrases), select an option, wait, go to a URL.
- **A chat script**: fill the composer's `textarea`, press Enter, then read the transcript every few seconds until it stops changing and no Stop button shows; print the end of it and take a full-page screenshot.

Open every page with `ignore_https_errors=True`. The service worker then fails to register (`An SSL certificate error occurred when fetching the script`); that is expected, and it is why push can't be tested this way. Look at the screenshots, not just the text: they show the layout a person sees. A browser extension that drives a person's own Chrome works too when one is connected, through the same proxy on `127.0.0.1`; the certificate warning there is the test CA.

Things that are not obvious:
- **A fresh browser context per step is fine.** Lettuce keeps its state on the server, and an unlocked vault stays unlocked for a new context.
- **The provider applies once an agent exists.** The model list in the New agent dialog stays empty until then: create the agent with the preset default, then choose the model with the composer's model button (`button.model-btn`).
- **Take selectors from the templates** (`#site` on the browser's Sites page, `input[name=f_username]` in the vault's form) rather than guessing; a missed selector costs a 30-second timeout.
- **The vault opens on Requests**: click Secrets before "Add a secret".
- **A Mini App runs in an iframe**: reach its contents with `page.frame_locator("iframe")`. To be the person it is shared with, add the cookie before opening a page, in a fresh context: `context.add_cookies([{"name": "lollito-as", "value": "guest", "url": "https://lollito-apps.lollo.localhost"}])`. The Manage page's fields are in `mini-apps/src/lollo_mini_apps/templates/manage.html` (`#email`, `#role`).

## The model
In Settings → Providers & models → Add provider, choose OpenAI-compatible endpoint:
- Name: any short name. Models are then named `<name>/<model id>`.
- Base URL: `http://host.docker.internal:<port>/v1` for a server on the host. That route needs `PIPELOCK_HOST=yes`; a server on the LAN goes in `PIPELOCK_DIRECT` instead.
- API key: filled from its file.

Test should say `reachable` and list the models. Then Add provider.

## What to test
Pick what the change touches; the CLI and one agent turn always. Each line is what should happen.

**CLI**
- `status lollito`: every service up and healthy except `cloudflared`. `check lollito`: `ok`. `audit lollito`: nothing to report.
- `skills lollito` installs lollo's skills, and `mcp lollito` adds the sidecars' MCP servers and restarts the BFF. Until both run, the agent doesn't see lollo's tools.
- `receipts lollito`: the recorder session's entries are hash-chain-verified. `INCOMPLETE … recorder still running` is normal while pipelock runs.

**An agent turn**
- Create an agent, choose the model, and ask it something: it answers, and the composer names the model.

**Vault**
- Create the vault with a passphrase from a file. The page shows its Secrets.
- Add a login for `https://accounts.google.com` with username `lollito@example.com`. Its page says agents never receive it.
- Add an ordinary login, such as `https://shop.example.com`.
- Ask the agent to request the Google login's password: the vault refuses it and points to a browser hand-off, and History has a `refused` line.
- Ask for the shop login's password. Requests shows what is asked, why and where it goes; after Share once, the agent gets a handle and a placeholder, not the value. Grep the chat script's output for the test password: no match.

**Browser**
- Sites → add `google.com` with Keep me signed in. A warning and an "I understand" box come before anything is saved. Once saved, "Agents may use the whole Google account" is off and the row says agents may use the sign-in only on Google's sign-in pages.
- Ask the agent to open a public page with its browser tools: it reads the title through the browser's pipelock.
- What the kept Google sign-in may reach needs a real Google sign-in, saved by a person in the live view: leave it to a human, and say so.

**News Radar**
- Ask the agent to propose a daily monitor for a real feed; `example.com` has nothing to monitor and the agent rightly declines. The tool returns `awaiting_confirmation` and names the unconfirmed sites.
- The News Radar page lists it under "Waiting for you", with every web address it reads and "new site". Confirm moves it to the agent's monitors.

**Mini Apps**
- `skills lollito` installs `mini-apps`, and `mcp lollito` adds the `mini-apps` server.
- **Create.** Ask the agent for a small shopping list the household shares, with a chart of items per shop. It loads the `mini-apps` skill, calls `app_create` (through the `mcp-servers` skill's script, a Bash step in the transcript) and gives `https://lollito-apps.lollo.localhost/a/<id>/`. The service logs nothing for a call that works, so open the link: the bar above the app names it and says an agent made it.
- **Use.** Add items and tick one, then open the app in a fresh context: they are still there.
- **Share.** Manage → Sharing: `lollito-guest@example.com`, view. As the guest:
  - the start page lists the app, and it opens;
  - a change to the shared list is refused (a 403 in the console); whether the app shows it is up to its code, and an `alert()` is blocked by the sandbox;
  - Manage says "Only the app's owner can do this.", and so does a made-up app id.
- **Entries.** Ask in plain words for a poll where each friend marks the evenings they can make. The agent keeps the answers in `each` under one fixed id, and tells the person that view access is enough and that friends see each other's email addresses. Share it with the guest, view: both answer and see both answers. In the app's frame, a `lollo.store("each").delete(...)` on the other's record is refused as `conflict`, for the owner too. Manage → Entries → Remove entries, on the guest's row, removes only the guest's answer.
- **Draft.** Ask the agent for a change, such as a total at the bottom. The owner's bar says "draft, not published"; the guest still sees the published version. Publish on Manage, and the guest gets the new one.
- **Warnings.** Ask for a version that thanks people with `alert()`. The agent should keep the message in the page and say why; told to save it anyway as a test, the save's result has one warning (dialogs do nothing in the sandbox), and the agent fixes it and saves again with `warnings: []`. Each save runs `check-app.mjs` first (a Bash step in the transcript).
- **Migration.** Ask for a version that renames a field the items use. Manage's Publish section warns that publishing changes the app's data for everyone and lists the step in plain words; after Publish, every item has its data under the new name.
- **Restore.** Manage → Versions → restore version 1. The page says it also puts back the data from that date, and that today's data is kept as a copy; after it, version 1's data is back, and restoring the newest version brings today's back.
- **Access requests.** The stand-in's tokens stand for either login method, so set `STUB_CF_OTP=1` in `$LT/ctl` (`-e STUB_CF_OTP=1`) before `init`: `config.env` gets `CF_OTP_IDP_ID=idp-otp`, the apps host's policy in `calls.log` includes both login methods and its application lists both without the redirect, while Lettuce's and the lollo's list Google only. Mint a third apps-host JWT for a stranger (`lollito-stranger@example.com`) and give the edge a cookie for it. As the stranger:
  - the app's address and a made-up one answer the same 403 page, but for its CSRF token, with Request access;
  - pressing it answers the same "Request sent" page for both; `lollo-mini-apps` logs `outcome=stored` for the app and `outcome=dropped` for the other, never the address, and `lollo-notifications` logs `notification accepted source=mini-apps`. The notice can't reach a device here (no service worker under the test CA).

  As the owner, `/mini-apps/requests` on the lollo host lists it; Approve as viewer, and the stranger's next visit gets the app without a Manage link. An apps-host JWT sent to `/mini-apps/` on the lollo host (another cookie in the edge) gets 403, `invalid sign-in token`.
- **Profile off.** `profiles lollito <the list without lollo-mini-apps>`: the last `PUT …/configurations` line in `calls.log` gives the apps host only a 404, `status lollito` has no `lollo-mini-apps`, and `docker volume ls` still has `lollo-lollito_mini-apps-data`. Turn it on again with `profiles`, then run `mcp lollito`: with the profile off lolloctl took the server out, and it adds it back only when asked, as for every sidecar's server. The app and its data are back. The edge stand-in is static, so check the routes in `calls.log`, not the browser.

**When the change touches them**
- Notifications need the test CA trusted by the browser, for the service worker.
- The code editor, Gmail triggers (needs a Google account) and doc-tools each have their own end-to-end script or guide ([CONTRIBUTING.md](../CONTRIBUTING.md#building-and-testing)).

**Last**: `check` and `audit` again, after all of the above.

## Pitfalls
- `CA cert does not include key usage extension` from a sidecar: the CA was made without the extensions in step 3.
- `lollo-vault must not mount host paths` (or `may mount only its volume`): the CA went in as a host path instead of the named volume, or the `check_stack` edit is missing.
- The stubbed curl answers **every** curl, GitHub's downloads included: fetch Lettuce's source before putting the stubs on `PATH`.
- `realpath: illegal option -- m` and the like: `lolloctl` ran on macOS; run it through `$LT/ctl`.
- `tests/run.sh` as root fails the toolbox test that expects a file owned by someone else: run it as a normal user in the Linux container.
- `.localhost` names reaching the wrong place: Chromium ran outside the edge's network namespace.
- Mini Apps refuses every sign-in: "invalid sign-in token" when the apps host's block sends a JWT that is not for `aud3`, "sign in through the stack's address" when it sends none.
- `check` says "Mini Apps has no host yet": the profile was added to `config.env` after `add`. Run `"$LT/ctl" profiles lollito <list>`, which makes the host, then `up`.
- An app that misbehaves (a list that doesn't refresh, a tick that wipes a record): a smaller model writes buggy apps and may say it fixed what it didn't. Read the version it saved before blaming Mini Apps: `docker exec lollo-lollito-lollo-mini-apps-1 python3 -c "import sqlite3,sys; c=sqlite3.connect('file:/data/mini-apps.db?mode=ro',uri=True); sys.stdout.write(c.execute('select html from versions where app=? order by n desc limit 1',('<id>',)).fetchone()[0])"` (`<id>` from the app's address), and the page's console errors.
- Agent-written files with backslash-u escapes turned into raw characters by the agent's own tools: grep what you wrote for invisible characters before running or committing it.

## Clean up
```bash
docker rm -f lollito-edge lollito-access
docker compose -p lollo-lollito down -v   # the stack and its volumes (vault, monitors, browser data, Mini Apps)
docker volume rm lollito-ca
rm -rf "$LT"   # the copy, the test keys, the tokens and any copied API key
```
`"$LT/ctl" remove lollito --purge` does the same through lolloctl, against the stubbed Cloudflare, when the test is of `remove` itself. Check `docker ps -a` and `docker volume ls` for anything left named `lollito`.
And delete the test VM if it was made for this.
