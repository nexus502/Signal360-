FROM python:3.12-slim

# Create a non-root user for security
RUN useradd -r -s /bin/false -m -d /app signal360

WORKDIR /app

# Copy application files (database is excluded via .dockerignore)
COPY --chown=signal360:signal360 . .

# Data directory — mount a volume here for SQLite persistence
RUN mkdir -p /data && chown signal360:signal360 /data

USER signal360

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/api/health', timeout=4)"

ENTRYPOINT ["sh", "deploy/entrypoint.sh"]
