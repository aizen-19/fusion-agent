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
# so several worker processes would each see only part of them. The long timeout covers
# a slow model answer plus a fallback model.
# Put this behind an HTTPS reverse proxy: the user's token travels in a header.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "8", \
     "--timeout", "120", "--access-logfile", "-", "fusion_agent.web.wsgi:create()"]
