FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends wget && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 8000

# Mirrors the compose healthcheck: readiness (Postgres/Qdrant/Neo4j), not just
# liveness. Compose overrides this definition but standalone `docker run` gets it.
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=30 \
  CMD wget -q -T 3 -t 1 -O - http://localhost:8000/api/v1/ready | grep -q '"success":true' || exit 1

CMD ["sh", "-c", "python -m app.seed && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
