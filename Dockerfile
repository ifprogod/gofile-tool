FROM python:3.13-slim@sha256:09a17cad02668ae61ece136b4fd36ac3849e14f670ebedb637ea3e15580525bc
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
WORKDIR /app
COPY pyproject.toml LICENSE NOTICE ./
COPY LICENSES ./LICENSES
COPY constraints/quality-py313-linux.txt ./constraints/quality-py313-linux.txt
COPY src ./src
COPY docs/PYPI_DESCRIPTION.md ./docs/PYPI_DESCRIPTION.md
RUN python -m pip install --no-cache-dir --upgrade pip==26.0.1 \
    && python -m pip install --no-cache-dir -c constraints/quality-py313-linux.txt '.[browser]' \
    && python -m playwright install --with-deps chromium \
    && python -m pip uninstall -y pip \
    && apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 gft \
    && mkdir -p /downloads && chown gft:gft /downloads
USER 10001:10001
WORKDIR /downloads
HEALTHCHECK --interval=60s --timeout=10s --retries=2 CMD ["gft", "--version"]
ENTRYPOINT ["gft"]
CMD ["--help"]
# Sandbox remains enabled. Some container runtimes require user-namespace/seccomp
# configuration; never automatically add --no-sandbox as a fallback.
