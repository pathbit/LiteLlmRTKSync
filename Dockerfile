# ==============================================================================
# LiteLlmRTKSync: LiteLLM virtual key, credential and rate-limit synchronizer
# ==============================================================================

# CI and releases pass the older of the two tested branches.
ARG PYTHON_VERSION=3.14
FROM python:${PYTHON_VERSION}-alpine

LABEL org.opencontainers.image.title="LiteLlmRTKSync"
LABEL org.opencontainers.image.description="Inspects LiteLLM virtual keys, provider credentials and rate-limit coherence"
LABEL org.opencontainers.image.authors="Eliel Sousa <eliel@pathbit.co>"
LABEL org.opencontainers.image.source="https://github.com/pathbit/LiteLlmRTKSync"

WORKDIR /app

# Required, isolated creation of the Virtual Environment
RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
ENV VIRTUAL_ENV="/opt/venv"

# Optional build so the dashboard can act as a SAML 2.0 Service Provider.
# The lxml and xmlsec versions below use the same libxml2 on ARM64 and AMD64.
ARG ENABLE_SAML=0
RUN if [ "$ENABLE_SAML" = "1" ]; then \
      pip install --no-cache-dir --only-binary=:all: python3-saml==1.16.0 lxml==6.1.3 xmlsec==1.3.18 && \
      python -c "from onelogin.saml2.auth import OneLogin_Saml2_Auth"; \
    fi

ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/src
# No DB_PATH or OMNIROUTE_URL: both came from the siblings, which read a SQLite
# database on disk and talk to their gateway. This project reads the LiteLLM
# admin API (see client.py) and no code here reads those variables. The proxy
# address has a single owner, the default in config.py, and repeating it in the
# image was exactly what let the two values drift apart.
ENV SYNC_INTERVAL=300
ENV REFRESH_MARGIN=900
ENV WEB_PORT=9090
ENV WEB_HOST=0.0.0.0
ENV ENABLE_WEB_DASHBOARD=1

COPY src/ /app/src/
COPY pyproject.toml README.md LICENSE /app/

# Install the package inside the virtual environment
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -e .

# Created in the image, with the owner compose uses: a named volume inherits the
# owner of the directory it covers. Without this it is born owned by root and the
# process (uid 1000) cannot write its own log.
RUN mkdir -p /app/logs && chown -R 1000:1000 /app/logs

EXPOSE 9090

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD /opt/venv/bin/python3 -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['WEB_PORT'] + '/healthz', timeout=3)" || exit 1

ENTRYPOINT ["/opt/venv/bin/python3", "-m", "litellm_rtksync.cli"]
CMD ["--daemon"]
