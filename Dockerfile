FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first so code changes do not bust this layer.
COPY requirements.txt ./
RUN pip install --upgrade pip \
    && pip install -r requirements.txt

COPY backend ./backend
COPY frontend ./frontend
COPY models ./models
COPY scripts ./scripts
COPY README.md PROJECT_STRUCTURE.md ./

RUN useradd --create-home --shell /bin/sh cinemind \
    && chown -R cinemind:cinemind /app
USER cinemind

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT}/api" > /dev/null || exit 1

ENTRYPOINT ["sh", "scripts/docker-entrypoint.sh"]
