# Self-hosted agent-memory-mini HTTP server.
# Build:  docker build -t agent-memory-mini .
# Run:    docker run -d -p 127.0.0.1:8765:8765 -e AGENT_MEMORY_TOKEN=change-me -v agent-memory-data:/data agent-memory-mini
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AGENT_MEMORY_STORE=/data/memory.jsonl

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 agentmemory \
    && mkdir -p /data \
    && chown agentmemory:agentmemory /data

USER agentmemory
VOLUME ["/data"]
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/health', timeout=4)"

# Token comes from AGENT_MEMORY_TOKEN; when unset, serve generates one
# and prints it to the container log at startup.
CMD ["agent-memory", "serve", "--host", "0.0.0.0", "--port", "8765"]
