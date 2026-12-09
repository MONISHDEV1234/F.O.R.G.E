# F.O.R.G.E. in one image: the API serves the built web UI on port 8000.
FROM node:24-slim AS web
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# The build type-checks tests that import the machine config.
COPY backend/config /backend/config
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    FORGE_STATIC_DIR=/app/web DB_PATH=./data/forge.db FORGE_MODEL_DIR=./data/models
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app backend/app
COPY backend/config backend/config
COPY data/processed data/processed
COPY --from=web /src/dist web
RUN useradd --system --uid 10001 forge && mkdir -p backend/data && chown forge backend/data
USER forge
WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
