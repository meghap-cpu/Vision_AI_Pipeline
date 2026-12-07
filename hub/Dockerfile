# api-dashboard: the hub's API. Multi-arch base (Jetson arm64 and x86).
# Base pinned by digest (multi-arch: Jetson arm64 and x86)
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
# which code this is (hub/app/version.py): the version from hub/compose.yaml, the commit from tools/release_hub.sh
ARG VERSION=dev
ARG GIT_COMMIT=unknown
ENV HUB_VERSION=$VERSION HUB_COMMIT=$GIT_COMMIT
LABEL org.opencontainers.image.version=$VERSION org.opencontainers.image.revision=$GIT_COMMIT
EXPOSE 8100
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8100"]
