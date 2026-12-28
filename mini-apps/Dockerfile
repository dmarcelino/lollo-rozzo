# The Mini Apps lollo sidecar (see docs/mini-apps.md). Built by lolloctl via
# compose/mini-apps.yml; tests/run-sidecar.sh builds the `test` stage and runs it.
# Both pass the shared package as the build context named `lollo-common`.

# The libraries the service inlines into app documents (mini-apps/README.md),
# pinned by version and by the npm registry's SHA-512 of the tarball (its
# `dist.integrity`, as hex). Renovate moves the versions;
# `scripts/renovate-post-upgrade.sh mini-apps-libs` writes the hashes.
ARG HTM_VERSION=3.1.1
ARG HTM_SHA512=f7cdd5ca0f0dc1413b26467a3663aaa4267eb21d5b2afda2613954933956980e490f669c2a8c5de0a5716cc9b15fff399ad7dd9c399316834a720e43180bf135
ARG CHARTJS_VERSION=4.6.3
ARG CHARTJS_SHA512=29b17d5c9dd4484fdeaa1879c8d261e5f348bbfc83b5569b61a364d92b9e1bceb0a663785cf029f840223ac4cc41676f9e15040dfbea777449b8cdfb71610a5e

FROM python:3.14-slim AS libs
ARG HTM_VERSION
ARG HTM_SHA512
ARG CHARTJS_VERSION
ARG CHARTJS_SHA512
COPY libs.py /tmp/libs.py
RUN mkdir /libs && python /tmp/libs.py /libs \
      htm "$HTM_VERSION" "$HTM_SHA512" preact/standalone.umd.js htm-preact-standalone.umd.js \
      chart.js "$CHARTJS_VERSION" "$CHARTJS_SHA512" dist/chart.umd.min.js chart.umd.min.js

FROM python:3.14-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY --from=lollo-common . /tmp/lollo-common
RUN pip install --root-user-action=ignore /tmp/lollo-common && rm -rf /tmp/lollo-common
COPY pyproject.toml ./
COPY src ./src
RUN pip install --root-user-action=ignore .
COPY --from=libs /libs /app/libs

FROM base AS test
RUN pip install --root-user-action=ignore ".[test]"
COPY tests ./tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM base
# A fixed non-root user that owns /data, so the named volume Docker creates on
# first start inherits that ownership.
RUN groupadd --system --gid 10006 mini-apps \
 && useradd --system --uid 10006 --gid 10006 --no-create-home mini-apps \
 && mkdir /data && chown 10006:10006 /data && chmod 700 /data
USER 10006
VOLUME /data
# 8000: the apps host and /mcp; 8001: the owner pages under /mini-apps/ on the lollo host.
EXPOSE 8000 8001
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"]
CMD ["python", "-m", "lollo_mini_apps"]
