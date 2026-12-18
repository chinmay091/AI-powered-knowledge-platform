# Backend image for benchmarks: API under gunicorn, Celery worker, and the bench scripts.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /repo/backend

COPY requirements.txt /repo/
# CPU-only build of the pinned torch version, to skip the CUDA packages
RUN pip install --no-cache-dir torch==2.10.0 --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r /repo/requirements.txt

# Bake the embedding model into the image so no run starts with a download
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"

COPY backend/ /repo/backend/
COPY bench/ /repo/bench/

CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "4"]
