# Knowledge Platform

An AI-powered Retrieval-Augmented Generation (RAG) system that lets teams upload documents, ask questions, and get accurate answers that cite their source files. The platform processes files into vector embeddings, performs hybrid search (semantic + keyword), and uses Google Gemini to generate grounded responses with built-in hallucination detection.

## Architecture

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   Frontend   │────▶│  Django API  │────▶│   Gemini    │
│  (Templates) │◀────│  (DRF)      │◀────│   2.5 Flash │
└─────────────┘     └──────┬──────┘     └─────────────┘
                           │
              ┌────────────┼────────────┐
              ▼            ▼            ▼
        ┌──────────┐ ┌──────────┐ ┌──────────┐
        │ Postgres │ │  Qdrant  │ │  MinIO   │
        │ (meta +  │ │ (vector  │ │ (file    │
        │  FTS)    │ │  search) │ │  storage)│
        └──────────┘ └──────────┘ └──────────┘
              ▲
              │
        ┌──────────┐
        │  Celery  │◀── Redis (broker)
        │ (worker) │
        └──────────┘
```

## Key Features

- **Multi-format document parsing** — PDF (pdfplumber), DOCX, CSV/Excel, plain text with structure preservation (headings, tables → markdown)
- **Structure-aware chunking** — splits on document headings, keeps tables intact, falls back to paragraph-level splitting for large sections
- **Hybrid search** — Qdrant vector search + Postgres full-text search, merged via Reciprocal Rank Fusion (RRF)
- **Intelligent query planning** — classifies queries (simple / multi-part / conversational), decomposes complex questions into sub-queries, caches repeated answers via Redis
- **Response validation** — second Gemini call verifies answer groundedness, checks that cited filenames exist in the workspace, confidence scoring
- **Agentic RAG** — Gemini tool-calling decides when to search documents vs. answer directly
- **Workspace isolation** — multi-tenant workspaces with user authentication (JWT)
- **Async processing** — Celery workers handle document ingestion without blocking the API

## Tech Stack

| Layer | Technology |
|---|---|
| Backend API | Python, Django REST Framework |
| Relational DB | PostgreSQL 17 (metadata + full-text search) |
| Vector DB | Qdrant (semantic similarity search) |
| Object Storage | MinIO (S3-compatible file storage) |
| Task Queue | Celery + Redis |
| Cache | Redis (query result caching) |
| Embeddings | sentence-transformers (`all-MiniLM-L6-v2`, local) |
| LLM | Google Gemini 2.5 Flash (answer generation + tool-calling) |
| Frontend | Django templates, Tailwind CSS, vanilla JS |

## Getting Started

### Prerequisites

- Python 3.12+
- Docker & Docker Compose
- Google Gemini API key

### 1. Start Infrastructure

```bash
docker compose up -d
```

This starts PostgreSQL, Redis, Qdrant, and MinIO.

### 2. Set Up Backend

```bash
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # macOS/Linux

pip install -r requirements.txt
```

### 3. Configure Environment

Create a `.env` file in the project root:

```env
SECRET_KEY=your-django-secret-key
DEBUG=True

# Database
DB_NAME=knowledge_platform
DB_USER=postgres
DB_PASSWORD=postgres
DB_HOST=127.0.0.1
DB_PORT=5433

# Redis
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/0
REDIS_URL=redis://localhost:6379/1

# MinIO
MINIO_ENDPOINT=localhost:9000
MINIO_ACCESS_KEY=minio
MINIO_SECRET_KEY=minio123
MINIO_BUCKET_NAME=documents

# Qdrant
QDRANT_HOST=localhost
QDRANT_PORT=6333

# Gemini
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL=gemini-3.5-flash-lite

# RAG tuning
RAG_TOP_K=5
RAG_SCORE_THRESHOLD=0.1
QUERY_CACHE_TTL=3600
```

### 4. Initialize Database

```bash
cd backend
python manage.py migrate
python manage.py createsuperuser
```

### 5. Run the Application

You need **two terminals**:

**Terminal 1 — Django server:**
```bash
cd backend
python manage.py runserver
```

**Terminal 2 — Celery worker:**
```bash
cd backend
celery -A config worker --loglevel=info --pool=solo
```

> **Note:** `--pool=solo` is required on Windows. On Linux/macOS, you can omit it for better concurrency.

The app is now running at `http://127.0.0.1:8000`.

### 6. Run Tests

```bash
cd backend
python -m pytest
```

The tests need the Docker services from step 1 running. CI runs the same suite on every push (`.github/workflows/ci.yml`).

## Benchmarks

Retrieval latency per stage, load tests at 1/10/50 users, retrieval quality on BEIR FiQA and ingestion throughput are in [BENCHMARKS.md](BENCHMARKS.md), each with the script that produced it. A Prometheus + Grafana stack for watching retrieval latency live starts with `docker compose --profile bench up -d --build`.

## How It Works

### Document Ingestion Pipeline
One async Celery task runs these steps in sequence:

1. User uploads a file → stored in MinIO
2. Celery task extracts text (preserving tables, headings)
3. Structure-aware chunker splits text into meaningful chunks
4. Sentence-transformers generates embeddings locally
5. Chunks saved to PostgreSQL, vectors to Qdrant, full-text index updated

### Query Pipeline
1. **Query Planner** checks cache → classifies query type → decomposes if multi-part
2. **Hybrid Retriever** runs Qdrant vector search + Postgres keyword search in parallel
3. **RRF Merger** combines results from both search types
4. **Gemini Agent** generates answer with source citations via tool-calling
5. **Response Validator** checks groundedness and verifies cited filenames
6. Result cached in Redis for repeated queries

## Docker Services

| Service | Port | Purpose |
|---|---|---|
| PostgreSQL | 5433 | Relational metadata + full-text search |
| Redis | 6379 | Celery broker + query cache |
| Qdrant | 6333, 6334 | Vector database |
| MinIO | 9000 (API), 9001 (console) | File storage |

## License

MIT
