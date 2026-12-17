# The mail screen (see mail-screen/README.md): one email in, a level and reason
# codes out. Built by lolloctl via compose/mail-screen.yml; tests/run-sidecar.sh
# builds the `test` stage and runs it. Both pass the shared package as the
# build context named `lollo-common`.
FROM python:3.14-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY --from=lollo-common . /tmp/lollo-common
RUN pip install --root-user-action=ignore /tmp/lollo-common && rm -rf /tmp/lollo-common
COPY pyproject.toml ./
COPY src ./src
RUN pip install --root-user-action=ignore .

FROM base AS test
RUN pip install --root-user-action=ignore ".[test]"
# The evaluation's converters run on the operator's host; their tests run here.
COPY eval ./eval
COPY tests ./tests
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

FROM base
# A fixed non-root user. The service keeps nothing: no volume, no home, and a
# read-only root with /tmp only (compose/mail-screen.yml).
RUN groupadd --system --gid 10006 mailscreen \
 && useradd --system --uid 10006 --gid 10006 --no-create-home mailscreen
USER 10006
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"]
CMD ["python", "-m", "lollo_mail_screen"]
