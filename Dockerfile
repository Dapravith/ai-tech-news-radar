# Shadow-only image. No secrets, Telegram publishing or Hermes runtime are baked in.
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN groupadd --gid 10001 radar && useradd --uid 10001 --gid 10001 --home-dir /app --no-create-home radar
COPY --chown=10001:10001 src/agent/news_radar.py src/agent/trending_radar.py src/agent/channel_digest.py src/agent/cambodia_brief.py ./src/agent/
COPY --chown=10001:10001 src/agent/memory.py src/agent/lessons.py ./src/agent/
COPY --chown=10001:10001 src/tools/sources.py src/tools/cli.py src/tools/rss.py src/tools/clock.py src/tools/stories.py ./src/tools/
COPY --chown=10001:10001 src/api/media.py ./src/api/
COPY --chown=10001:10001 src/harness/trace.py src/harness/__main__.py ./src/harness/
COPY --chown=10001:10001 src/models/openrouter.py ./src/models/
COPY --chown=10001:10001 src/prompts/digest.py ./src/prompts/
COPY --chown=10001:10001 data/ ./data/
RUN mkdir -p /app/state /app/out && chown -R 10001:10001 /app/state /app/out
USER 10001:10001
ENTRYPOINT ["python"]
CMD ["-m", "src.agent.cambodia_brief", "--dry-run", "--test-mode"]
