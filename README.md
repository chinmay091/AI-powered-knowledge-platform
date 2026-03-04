# Knowledge Platform

A RAG (Retrieval-Augmented Generation) application that lets users upload documents and ask questions about them. The system processes uploaded files into vector embeddings, stores them in a vector database, and uses Google Gemini to generate answers grounded in the actual document content.

## Tech Stack

- **Python / Django REST Framework** — backend API
- **PostgreSQL** — relational data (users, workspaces, documents, query logs)
- **Celery + Redis** — async task queue for document processing
- **Qdrant** — vector database for semantic search
- **sentence-transformers (all-MiniLM-L6-v2)** — local embedding model
- **Google Gemini 2.5 Flash** — LLM for answer generation and tool-calling
- **MinIO** — S3-compatible object storage for uploaded files
- **Tailwind CSS + vanilla JS** — lightweight frontend served via Django templates
