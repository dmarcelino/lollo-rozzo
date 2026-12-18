# lollo-outlook-signin: Debian's Chromium headless shell, started for one
# connection at a time by supervisor.py, with its sandbox on (outlook/signin/
# README.md). lollo-outlook drives it over the DevTools protocol to sign the
# person in to Outlook on the page, and to renew the token. Built by lolloctl via
# compose/outlook.yml, which runs it with a read-only root, /tmp on tmpfs, every
# capability dropped, no-new-privileges and browser/engine/seccomp.json, on the
# internal outlook-signin network only. `tests/run.sh` builds the `test` stage
# and runs it the same way.
FROM python:3.14-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
# The headless shell (no X server, GTK or VNC), tini as PID 1, and fonts for a
# sign-in page in the common scripts. Mesa's drivers and the LLVM they need
# (about 180 MB) are removed: the shell renders with SwiftShader and never loads
# them, though libgbm, which it links, depends on them; so is Vulkan's validation
# layer. The build fails if a library Chromium links is missing.
RUN apt-get update && apt-get install -y --no-install-recommends \
      tini chromium-headless-shell \
      fontconfig fonts-liberation fonts-noto-core fonts-wqy-zenhei \
 && dpkg --purge --force-depends mesa-libgallium libllvm19 libz3-4 \
 && rm -f /usr/lib/chromium/libVkLayer_khronos_validation.so \
 && rm -rf /var/lib/apt/lists/* /var/cache/apt/* \
 && test -x /usr/lib/chromium/chromium-headless-shell \
 && ! ldd /usr/lib/chromium/chromium-headless-shell | grep 'not found'
RUN pip install --root-user-action=ignore websockets==17.4
WORKDIR /opt/signin
COPY supervisor.py healthcheck.py ./
RUN chmod 644 supervisor.py healthcheck.py \
 && groupadd --system --gid 10004 signin \
 && useradd --system --uid 10004 --gid 10004 --no-create-home --shell /usr/sbin/nologin signin
# The root is read-only and /tmp a tmpfs: Chromium and fontconfig write only
# under HOME, and each profile is a directory there, deleted after its connection.
ENV HOME=/tmp
USER 10004
EXPOSE 9000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --start-interval=2s \
  CMD ["python", "/opt/signin/healthcheck.py"]
ENTRYPOINT ["/usr/bin/tini", "--", "python", "/opt/signin/supervisor.py"]

# The image's own cases run inside it (tests/run.sh): pytest, and certutil to
# trust the fake Outlook's test CA, in this stage only. Its package is installed
# with dpkg: apt refuses to work beside the purged Mesa, and certutil needs only
# libraries already here.
FROM base AS test
USER root
RUN apt-get update && cd /tmp && apt-get download libnss3-tools && dpkg -i /tmp/libnss3-tools_*.deb \
 && rm -rf /var/lib/apt/lists/* /tmp/*.deb \
 && pip install --root-user-action=ignore pytest==9.2.0 cryptography==50.0.2
COPY tests/*.py ./tests/
USER 10004

FROM base
