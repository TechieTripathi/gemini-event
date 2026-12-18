# Shadow on Cloud Run: one container that serves the API and the built frontend.

# 1. Build the frontend
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 2. Python backend, which also serves the built frontend
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/app backend/app
# The four demo procedures. Every new instance starts with them, so they come back after a restart.
COPY backend/data/procedures backend/data/procedures
COPY --from=web /web/dist frontend/dist
WORKDIR /app/backend
ENV PORT=8080
CMD ["sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
