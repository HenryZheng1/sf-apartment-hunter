# Build from the repo root's backend folder:  docker build backend -t sf-apartment-hunter
# Mount a persistent disk at DATA_DIR holding app.db (or test.db) and chroma/, so writes survive restarts.
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data PORT=8000
WORKDIR /app
COPY requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
# Cache the local embedding model in the image so the first query does not download it.
RUN python -c "from chromadb.utils import embedding_functions as e; e.DefaultEmbeddingFunction()(['warm up'])"
COPY . backend/
EXPOSE 8000
CMD ["sh", "-c", "uvicorn backend.app:app --host 0.0.0.0 --port ${PORT}"]
