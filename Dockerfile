FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    WEB_PORT=8000
WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
RUN pip install ".[prod]" && useradd --system --no-create-home agent
USER agent

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s --start-period=10s \
  CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:'+os.environ['WEB_PORT']+'/healthz', timeout=3)"

# ONE worker with threads, on purpose: conversations and rate limits live in memory,
# so several worker processes would each see only part of them. The app itself refuses a 7th
# simultaneous question and stops a question after 90 seconds between steps; gunicorn's
# --timeout only watches for a silent worker, it is not a deadline per request.
# --worker-tmp-dir /dev/shm: gunicorn writes a heartbeat file, and the root filesystem is
# read-only in docker-compose.yml. /dev/shm is always a writable memory filesystem.
# The port comes from WEB_PORT, so the health check and the server always agree.
# Put this behind an HTTPS reverse proxy: the user's token travels in a header.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${WEB_PORT} --workers 1 --threads 8 \
     --timeout 120 --worker-tmp-dir /dev/shm --access-logfile - 'fusion_agent.web.wsgi:create()'"]
