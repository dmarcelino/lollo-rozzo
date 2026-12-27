# outlook/signin

`lollo-outlook-signin`: the browser the person signs in to Outlook with, on the Outlook page, and that `lollo-outlook` renews the token with (openspec `outlook-rest-streamed-signin`). It is Debian's Chromium headless shell, started for one connection at a time by a small supervisor, with Chromium's sandbox on. It has no display: the person sees it through `lollo-outlook`'s screencast stream ([outlook/README.md](../README.md)).

## Files

- `Dockerfile`: `python:3.14-slim` (the sidecar's base, so the layers are shared), Debian's `chromium-headless-shell`, `tini` and fonts. Mesa's drivers and LLVM, which the shell never loads, are removed. The `test` stage adds pytest and `certutil`.
- `supervisor.py`: waits on port 9000; for a connection at `/<OUTLOOK_SIGNIN_SECRET>` it starts Chromium with fixed options and DevTools on a pipe, relays DevTools messages, and when the connection ends or its cap is reached, kills Chromium and deletes its profile. `/healthz` answers the health check.
- `healthcheck.py`: the container's health check.
- `tests/run.sh`: the image's cases, each in a hardened container (see Build and test).
- `tests/test_image.py`: the cases run inside the container: the secret, one connection, the sandbox, the user agent, a token seen from a page and its service worker on a fake Outlook over HTTPS, and the caps.

## How it plugs in

- `compose/outlook.yml` runs it under the `lollo-outlook` profile, on the internal `outlook-signin` network only, which it shares with `lollo-outlook` alone. Its proxy is `lollo-outlook`'s (`OUTLOOK_SIGNIN_PROXY`, port 8888), its only way out.
- `lollo-outlook` connects to `ws://lollo-outlook-signin:9000/<secret>?for=signin` for a sign-in (capped at 10 minutes) or `?for=renew` for a renewal (capped at 50 seconds), and speaks the DevTools protocol over it (`outlook/src/lollo_outlook/signin.py`).
- `lolloctl` gives it `OUTLOOK_SIGNIN_SECRET` (`ensure_outlook_signin_secret`) and `check_outlook` holds its isolation.

```mermaid
flowchart LR
  person([Person's browser]) -- "screencast and input, /outlook/signin/ws" --> outlook[lollo-outlook]
  outlook -- "DevTools over ws, the secret path" --> sup[supervisor]
  sup -- "pipe" --> chromium[Chromium headless shell]
  chromium -- "CONNECT, port 443 only" --> proxy[lollo-outlook's proxy :8888]
  proxy --> ms[(Microsoft's sign-in and Outlook)]
  subgraph signin [lollo-outlook-signin, network outlook-signin only]
    sup
    chromium
  end
```

## Rules

### Chromium's sandbox is always on
The supervisor refuses to start (exit 2) with any argument, or with an environment variable whose name or value would turn the sandbox off, as the browser engine's launcher does. It starts Chromium once at startup: if the sandbox fails there (Docker's default seccomp profile refuses the namespaces it needs), it exits 3 and never falls back. After a connection, it exits 3 only if Chromium failed the same way without ever answering over DevTools: a Chromium that answered ran sandboxed, whatever it logged. It answers a second connection with 409 while it is still stopping the last run's Chromium, which `lollo-outlook` waits out. The container runs with `browser/engine/seccomp.json`, the same file as the engine, so a change to it is reviewed once. `check_outlook` refuses a stack without it. Enforced by `tests/run.sh` (exit codes, and each renderer with seccomp-BPF, no new privileges, no capabilities and a PID namespace of its own).

### Chromium runs only while a connection is open
No Chromium while idle, and one connection at a time: a second is refused (409). When the connection closes, or its cap ends, the supervisor kills Chromium's process group and deletes its profile. A sign-in's cap is 10 minutes, a renewal's 50 seconds, so a client that forgets to close cannot keep a browser running. Enforced by `tests/test_image.py`.

### Nothing at rest
The root is read-only and `/tmp` a tmpfs; each profile is a new directory under it, deleted after its connection. The cookies that outlive a sign-in are kept by `lollo-outlook`, sealed (outlook/README.md), never here.

### Only `lollo-outlook` drives it
The DevTools endpoint is only at `/<OUTLOOK_SIGNIN_SECRET>` (at least 43 characters, compared in constant time), refuses a request that carries an `Origin`, and is on a network only `lollo-outlook` shares. The secret reaches the container as an environment variable, is never passed to Chromium and never logged. Chromium's DevTools are on a pipe, never a port.

### The only way out is `lollo-outlook`'s proxy
Every request goes to the proxy, loopback included (`<-loopback>`), QUIC is off and WebRTC may use only proxied UDP. The proxy takes CONNECT to port 443 of Microsoft's hosts and the hosts the person allowed, and refuses private addresses (outlook/README.md). The network is internal, so there is no route around it.

### It looks like a desktop Chrome
Chromium's version is read at start and the user agent set to a desktop Chrome's of that version, since Microsoft may refuse `HeadlessChrome`. `signin.py` also sets the client hints.

## Build and test

```bash
outlook/signin/tests/run.sh       # the image's cases (needs Docker on Linux with unprivileged user namespaces)
shellcheck -x outlook/signin/tests/run.sh
node scripts/check-doc-links.mjs
```

`tests/run-sidecar.sh outlook` runs `tests/run.sh` too when no pytest arguments are given. The image is about 540 MB on arm64 and 510 MB on amd64; the supervisor uses about 22 MiB while idle.
