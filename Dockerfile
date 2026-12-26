FROM ghcr.io/astral-sh/uv:0.13.9 AS uv

FROM python:3.12-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --all-extras --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --all-extras

# The voice that reads answers aloud: a program, its model and its speakers. Each is
# fixed: the program by its checksum here, the rest by versions inside the program.
FROM python:3.12-slim AS voice
ARG VOICE_RELEASE=v4.0.1 VOICE_VERSION=3.3.0
ENV HF_HOME=/opt/voice/model
WORKDIR /opt/voice
COPY deploy/voice.sha256 .
RUN python - <<'EOF'
import os, platform, urllib.request
release, version = os.environ["VOICE_RELEASE"], os.environ["VOICE_VERSION"]
name = f"pocket-tts-{version}-{platform.machine()}-unknown-linux-gnu.tar.gz"
address = "https://github.com/kyutai-labs/pocket-tts/releases/download"
urllib.request.urlretrieve(f"{address}/{release}/{name}", name)
EOF
RUN sha256sum --check --ignore-missing --strict voice.sha256 \
    && tar --extract --gzip --strip-components=1 --file pocket-tts-*.tar.gz \
    && rm pocket-tts-*.tar.gz voice.sha256
RUN for speaker in alba marius javert mary michael jane; do \
        ./pocket-tts generate --quiet --text Hello. --voice "$speaker" \
            --output-path /tmp/hello.wav || exit 1; \
    done

FROM python:3.12-slim
ENV PATH="/app/.venv/bin:/opt/voice:$PATH" \
    HF_HOME=/opt/voice/model \
    HF_HUB_OFFLINE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_CLIENT_SHOW_ERROR_DETAILS=none \
    STREAMLIT_CLIENT_TOOLBAR_MODE=viewer \
    DATALYST__FILES__DIR=/data/files
RUN groupadd --system datalyst && useradd --system --gid datalyst --home /app datalyst
RUN mkdir -p /data/files && chown -R datalyst:datalyst /data
WORKDIR /app
# Not owned by the user it runs as: Datalyst can't change its own code.
COPY --from=build /app/.venv /app/.venv
COPY --from=voice /opt/voice /opt/voice
COPY src ./src
COPY ui ./ui
COPY .streamlit ./.streamlit
USER datalyst
EXPOSE 8000 8501
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD python -c "import os, sys, urllib.request; port = os.getenv('HEALTH_PORT', '8000'); path = os.getenv('HEALTH_PATH', '/health'); urllib.request.urlopen(f'http://127.0.0.1:{port}{path}', timeout=4); sys.exit(0)"
ENTRYPOINT ["datalyst"]
CMD ["api", "--host", "0.0.0.0", "--port", "8000"]
