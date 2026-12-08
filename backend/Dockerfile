FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/srv
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core libharfbuzz-subset0 && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.lock .
ARG INCLUDE_TEST_DEPS=0
RUN if [ "$INCLUDE_TEST_DEPS" = "1" ]; then pip install --no-cache-dir --no-compile -r requirements.lock; else grep -vE "^(playwright|pytest|iniconfig|pluggy|pygments|colorama|pyee)==" requirements.lock > /tmp/runtime.lock && pip install --no-cache-dir --no-compile -r /tmp/runtime.lock && rm /tmp/runtime.lock; fi && pip check
COPY backend/app app
COPY backend/templates templates
COPY backend/alembic.ini .
COPY backend/migrations migrations
COPY backend/tests tests
COPY demo demo
COPY mcp_servers mcp_servers
RUN useradd --create-home --uid 10001 jobpilot
USER jobpilot
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
