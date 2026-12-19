FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    DOCAUDIT_RUNS_DIR=/tmp/docaudit_runs

WORKDIR /app

COPY pyproject.toml requirements.txt README.md ./
COPY src ./src
COPY api ./api
COPY data ./data

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir --no-deps .

EXPOSE 8000

CMD ["sh", "-c", "uvicorn docaudit.web.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
