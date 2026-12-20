FROM python:3.13-slim@sha256:09a17cad02668ae61ece136b4fd36ac3849e14f670ebedb637ea3e15580525bc
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
WORKDIR /app
COPY pyproject.toml LICENSE NOTICE ./
COPY LICENSES ./LICENSES
COPY constraints/quality-py313-linux.txt ./constraints/quality-py313-linux.txt
COPY src ./src
COPY docs/PYPI_DESCRIPTION.md ./docs/PYPI_DESCRIPTION.md
# The hashed constraints turn on pip's hash-checking mode, which refuses a local
# directory ("Can't verify hashes for these file:// requirements because they point
# to directories"), so the project is built into a wheel first and installed from a
# one-line requirements file that carries the wheel's own sha256. That needs pip
# 26.3.1 or newer: 26.0.1 does not apply the constraint pins to the wheel's
# dependencies and stops with "all requirements must have their versions pinned
# with ==".
# Playwright's bundled driver node links libatomic, which the slim base image lacks;
# without it the playwright CLI cannot even start to run "--with-deps".
# libatomic1 has no stable version pin across Debian mirrors; the base image is
# digest-pinned and `apt-get upgrade` below applies security updates for it.
# hadolint ignore=DL3008
RUN python -m pip install --no-cache-dir --upgrade pip==26.3.1 \
    && python -m pip wheel --no-cache-dir --no-deps --wheel-dir /wheels . \
    && python -c "import hashlib, pathlib; wheel = next(pathlib.Path('/wheels').glob('gofile_tool-*.whl')); pathlib.Path('/wheels/requirement.txt').write_text(wheel.as_posix() + '[browser] --hash=sha256:' + hashlib.sha256(wheel.read_bytes()).hexdigest() + '\n')" \
    && python -m pip install --no-cache-dir -c constraints/quality-py313-linux.txt -r /wheels/requirement.txt \
    && rm -rf /wheels \
    && apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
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
