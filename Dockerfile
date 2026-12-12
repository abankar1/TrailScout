# TrailScout's public website (trailscout.fyi). Deploy steps: docs/hosting.md.
#
#   docker build -t trailscout .
#   docker run --rm -p 8080:8080 trailscout                                # http://localhost:8080
#   docker run --rm -p 8080:8080 -e ANTHROPIC_API_KEY=... trailscout       # with agent mode
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TRAIL_SCOUT_PUBLIC=1 \
    TRAIL_SCOUT_CACHE_DIR=/data/cache \
    CREWAI_DISABLE_TELEMETRY=true \
    CREWAI_TRACING_ENABLED=false \
    OTEL_SDK_DISABLED=true \
    PORT=8080

WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt

# Only what the site needs: no tests, docs, config.json, cassettes or personal data (see .dockerignore).
COPY main.py ./
COPY trailscout ./trailscout
COPY data/trails.csv data/schedule.json ./data/
# No replay cassettes: the public site plans live (agent mode, or the rules), never from recordings.
COPY scripts/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

RUN useradd --create-home --uid 10001 scout && mkdir -p /data/cache && chown -R scout:scout /data \
    && chmod 0755 /usr/local/bin/docker-entrypoint.sh

EXPOSE 8080
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["sh", "-c", "exec uvicorn trailscout.web.app:app --host 0.0.0.0 --port \"$PORT\" --proxy-headers --forwarded-allow-ips '*' --no-access-log --timeout-graceful-shutdown 20"]
