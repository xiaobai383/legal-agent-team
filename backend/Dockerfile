FROM python:3.12-slim@sha256:57cd7c3a7a273101a6485ba99423ee568157882804b1124b4dd04266317710de

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.lock ./
RUN --mount=type=cache,target=/root/.cache/pip set -eu; \
    for attempt in 1 2 3; do \
        pip install \
            --require-hashes \
            --timeout 120 \
            --retries 5 \
            -r requirements.lock && exit 0; \
        if [ "$attempt" -eq 3 ]; then exit 1; fi; \
        echo "pip install failed; retrying with a clean download." >&2; \
        sleep 5; \
    done
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
