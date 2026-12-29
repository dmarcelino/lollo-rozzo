# The document tools (see docs/doc-tools.md): OfficeAgent.NET and the PDF MCP,
# with their own Python, under /opt/lollo-doc-tools. lolloctl builds it
# with plain `docker build` as lollo-doc-tools:<content hash> and copies the
# tree into the volume lollo-doc-tools-<content hash> (ensure_doc_tools_volume),
# which every stack with the lollo-doc-tools profile mounts read-only into its
# app-server (compose/doc-tools.yml): one copy per host, never run as a container.
# `tests/run-sidecar.sh doc-tools` builds the `test` stage and runs it.
#
# Upgrading OfficeAgent: change OFFICEAGENT_VERSION, then run
# `scripts/renovate-post-upgrade.sh officeagent`, which sets OFFICEAGENT_SHA256_AMD64
# and OFFICEAGENT_SHA256_ARM64 (the linux-x64 and linux-arm64 tarballs) from the
# release's SHA256SUMS, checked against `gh attestation verify`.
ARG OFFICEAGENT_VERSION=1.3.2
ARG OFFICEAGENT_SHA256_AMD64=649c23c82102a619653f283d2ddc65986a85da998963b16c1a199843fedda0bc
ARG OFFICEAGENT_SHA256_ARM64=9a1a39e5f39fd396c5555696824d71dfedf368af61928f1da5346c312eeb934c
ARG PYTHON_VERSION=3.14.11

FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

# Debian 12, one release behind the app-server's 13: what is built against the
# older glibc runs there.
FROM debian:12-slim AS base
ENV PIP_NO_CACHE_DIR=1 UV_NO_CACHE=1 UV_PYTHON_DOWNLOADS=manual UV_LINK_MODE=copy PYTHONDONTWRITEBYTECODE=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*
COPY --from=uv /uv /usr/local/bin/uv

FROM base AS office
ARG OFFICEAGENT_VERSION
ARG OFFICEAGENT_SHA256_AMD64
ARG OFFICEAGENT_SHA256_ARM64
ARG TARGETARCH
RUN case "$TARGETARCH" in \
      amd64) arch=x64 sum=$OFFICEAGENT_SHA256_AMD64 ;; \
      arm64) arch=arm64 sum=$OFFICEAGENT_SHA256_ARM64 ;; \
      *) echo "doc-tools: no OfficeAgent build for ${TARGETARCH:-an unknown platform}" >&2; exit 1 ;; \
    esac \
 && curl -fsSL -o /tmp/oa.tgz \
      "https://github.com/ilia-sokolov/OfficeAgent.NET/releases/download/v${OFFICEAGENT_VERSION}/officeagent-mcp-linux-${arch}.tar.gz" \
 && echo "${sum}  /tmp/oa.tgz" | sha256sum -c - \
 && mkdir -p /opt/lollo-doc-tools/office \
 && tar -xzf /tmp/oa.tgz -C /opt/lollo-doc-tools/office --no-same-owner --strip-components=1 \
 && rm /tmp/oa.tgz \
 && test -x /opt/lollo-doc-tools/office/officeagent-mcp

# The interpreter lives inside /opt/lollo-doc-tools: the venv records its
# absolute path, and the app-server sees only that directory.
FROM base AS python
ARG PYTHON_VERSION
RUN UV_PYTHON_INSTALL_DIR=/opt/lollo-doc-tools/python uv python install "$PYTHON_VERSION" \
 && uv venv --python "$(UV_PYTHON_INSTALL_DIR=/opt/lollo-doc-tools/python uv python find "$PYTHON_VERSION")" \
      /opt/lollo-doc-tools/venv
WORKDIR /src
COPY requirements.lock ./
RUN uv pip install --python /opt/lollo-doc-tools/venv --require-hashes -r requirements.lock
COPY pyproject.toml ./
COPY src ./src
RUN uv pip install --python /opt/lollo-doc-tools/venv --no-deps . \
 && find /opt/lollo-doc-tools -name __pycache__ -prune -exec rm -rf {} +

FROM python AS test
RUN uv pip install --python /opt/lollo-doc-tools/venv pytest==9.2.0
COPY tests ./tests
ENV PATH=/opt/lollo-doc-tools/venv/bin:$PATH
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

# ICU for OfficeAgent's .NET, which the app-server's image lacks: only its three
# libraries, for bin/officeagent alone.
FROM base AS icu
RUN apt-get update \
 && apt-get install -y --no-install-recommends libicu72 \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /opt/lollo-doc-tools/icu \
 && for l in data i18n uc; do cp -L "$(find /usr/lib -name "libicu$l.so.72")" /opt/lollo-doc-tools/icu/ || exit 1; done

FROM base AS assemble
COPY --from=office /opt/lollo-doc-tools/office /opt/lollo-doc-tools/office
COPY --from=icu /opt/lollo-doc-tools/icu /opt/lollo-doc-tools/icu
COPY --from=python /opt/lollo-doc-tools/python /opt/lollo-doc-tools/python
COPY --from=python /opt/lollo-doc-tools/venv /opt/lollo-doc-tools/venv
COPY office/config.json /opt/lollo-doc-tools/office/config.json
COPY bin /opt/lollo-doc-tools/bin
COPY lib /opt/lollo-doc-tools/lib
RUN chmod -R a+rX,go-w /opt/lollo-doc-tools && chmod 0755 /opt/lollo-doc-tools/bin/*

# Only the tree, at the path the app-servers mount it: never run, only copied
# into the volume they share (ensure_doc_tools_volume in lolloctl).
FROM scratch
COPY --from=assemble /opt/lollo-doc-tools/ /opt/lollo-doc-tools/
