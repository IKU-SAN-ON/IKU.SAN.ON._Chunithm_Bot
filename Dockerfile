# Python runtime for the Discord bot.
#
# Security/deployment notes:
#   * The interpreter is pinned by minor version (3.14) so rebuilds stay predictable.
#   * The bot runs as an unprivileged service account (`bot`), never as root.
#   * Playwright's Chromium is installed into a shared, world-readable path instead
#     of /root/.cache, otherwise the non-root user cannot launch it.
#   * Only Chromium's headless shell is installed (the bot always launches with
#     headless=True), and only the OS libraries it actually needs are installed.
#     This avoids the full browser, ffmpeg, Xvfb, Mesa/LLVM GPU drivers and the
#     large CJK/emoji font package set pulled in by `playwright install --with-deps`.
#   * The SQLite database/state directory lives at /app/data; when it is bind-mounted
#     from the host, that directory must be writable by APP_UID/APP_GID (1000 by
#     default). Alternatively, use a named volume.

# ---------------------------------------------------------------------------
# Stage 1: build/install Python dependencies.
# Only site-packages is copied to the runtime stage, so pip, setuptools, build
# tooling and caches never reach the final image.
# ---------------------------------------------------------------------------
FROM python:3.14-slim-trixie AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

COPY requirements.txt ./
RUN pip install --prefix=/install -r requirements.txt \
    && find /install -name '__pycache__' -type d -prune -exec rm -rf {} + \
    && find /install -name '*.pyc' -delete

# ---------------------------------------------------------------------------
# Stage 2: runtime image.
# ---------------------------------------------------------------------------
FROM python:3.14-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app

# Dedicated service account. UID/GID 1000 is the usual first non-root user on
# Linux hosts, which keeps bind-mounted data directories writable by default.
ARG APP_UID=1000
ARG APP_GID=1000

RUN groupadd --gid "${APP_GID}" bot \
    && useradd \
        --uid "${APP_UID}" \
        --gid bot \
        --create-home \
        --shell /usr/sbin/nologin \
        bot

# Runtime libraries required by Chromium's headless shell (the direct
# dependencies reported by `ldd`), plus tini for correct PID 1/signal handling
# (`docker run` users get it too; compose also sets `init: true`). The t64
# package suffixes are the Debian 13 names.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        tini \
        fonts-liberation \
        libasound2t64 \
        libatk1.0-0t64 \
        libatk-bridge2.0-0t64 \
        libatspi2.0-0t64 \
        libcairo2 \
        libcups2t64 \
        libdbus-1-3 \
        libdrm2 \
        libfontconfig1 \
        libgbm1 \
        libglib2.0-0t64 \
        libnspr4 \
        libnss3 \
        libpango-1.0-0 \
        libx11-6 \
        libxcb1 \
        libxcomposite1 \
        libxdamage1 \
        libxext6 \
        libxfixes3 \
        libxkbcommon0 \
        libxrandr2 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /install/lib/python3.14/site-packages /usr/local/lib/python3.14/site-packages

# Install the headless shell only. `--only-shell` still fetches ffmpeg, which is
# only used for video recording, so drop it along with every non-English locale.
# pip/setuptools from the base image are not needed at runtime.
RUN python -m playwright install --only-shell chromium \
    && HEADLESS_SHELL="$(find "${PLAYWRIGHT_BROWSERS_PATH}" -type f \( -name headless_shell -o -name chrome-headless-shell \) | head -n 1)" \
    && test -n "${HEADLESS_SHELL}" \
    && ldd "${HEADLESS_SHELL}" > /tmp/headless-ldd.txt \
    && ! grep -q 'not found' /tmp/headless-ldd.txt \
    && rm -f /tmp/headless-ldd.txt \
    && find "${PLAYWRIGHT_BROWSERS_PATH}" -type f -path '*/locales/*' ! -name 'en-US.pak' -delete \
    && rm -rf "${PLAYWRIGHT_BROWSERS_PATH}"/ffmpeg-* \
    && chmod -R a+rX "${PLAYWRIGHT_BROWSERS_PATH}" \
    && rm -rf /usr/local/lib/python3.14/site-packages/pip \
              /usr/local/lib/python3.14/site-packages/pip-*.dist-info \
              /usr/local/lib/python3.14/site-packages/setuptools \
              /usr/local/lib/python3.14/site-packages/setuptools-*.dist-info \
              /usr/local/lib/python3.14/site-packages/_distutils_hack \
              /usr/local/lib/python3.14/site-packages/pkg_resources \
              /usr/local/lib/python3.14/site-packages/wheel \
              /usr/local/lib/python3.14/site-packages/wheel-*.dist-info \
              /usr/local/bin/pip /usr/local/bin/pip3

# Copy only what the bot needs at runtime. Local state (data/*.db), caches and
# secrets are excluded by .dockerignore and are not baked into the image.
COPY --chown=bot:bot bot.py ./
COPY --chown=bot:bot api ./api
COPY --chown=bot:bot cogs ./cogs
COPY --chown=bot:bot data ./data
COPY --chown=bot:bot exceptions ./exceptions
COPY --chown=bot:bot parser ./parser
COPY --chown=bot:bot services ./services
COPY --chown=bot:bot utils ./utils
COPY --chown=bot:bot views ./views
COPY --chown=bot:bot assets ./assets

# Make sure the state directory and log location are writable even without a
# volume. /app itself stays readable but not group/world-writable.
RUN mkdir -p /app/data \
    && chown bot:bot /app /app/data

USER bot

ENTRYPOINT ["/usr/bin/tini", "-s", "--"]
CMD ["python", "bot.py"]
