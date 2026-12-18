"""
Celery tasks for the document processing pipeline.
Upload → Extract → Chunk → Embed → Store
"""
import os
import uuid
import tempfile
import logging

from celery import shared_task
from django.db import transaction

from .models import Document, Chunk, DocumentStatus
from .extractors import get_extractor
from .chunkers import StructureAwareChunker
from .embedders import EmbeddingGenerator
from .storage import StorageClient
from .vector_store import VectorStore

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3)
def process_document(self, document_id: str):
    """Main pipeline task: extract → chunk → embed → store."""
    try:
        document = Document.objects.get(id=document_id)
        document.status = DocumentStatus.PROCESSING
        document.save()

        # Step 1: Download file from MinIO
        storage = StorageClient()
        temp_dir = tempfile.mkdtemp()
        temp_path = os.path.join(temp_dir, document.filename)
        storage.download_file(document.file_key, temp_path)

        # Step 2: Extract text
        ext = os.path.splitext(document.filename)[1].lower()
        extractor = get_extractor(ext)
        if not extractor:
            raise ValueError(f"No extractor available for {ext}")
        raw_text = extractor.extract(temp_path)

        # Step 3: Chunk the text
        chunker = StructureAwareChunker(max_chunk_size=1500, chunk_overlap=200)
        chunk_data = chunker.chunk(raw_text)

        # Step 4: Generate embeddings (batch)
        embedder = EmbeddingGenerator()
        texts = [c['content'] for c in chunk_data]
        embeddings = embedder.embed_batch(texts)

        # Step 5: Save chunks to DB and vectors to Qdrant
        vector_store = VectorStore()
        chunks = []
        qdrant_points = []

        for i, (chunk_info, embedding) in enumerate(zip(chunk_data, embeddings)):
            # Deterministic ID: a retry writes the same Qdrant point instead of a new one
            vector_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{document.id}:{chunk_info['chunk_index']}"))

            chunk = Chunk(
                document=document,
                content=chunk_info['content'],
                chunk_index=chunk_info['chunk_index'],
                section_title=chunk_info.get('section_title', ''),
                char_start=chunk_info['char_start'],
                char_end=chunk_info['char_end'],
                vector_id=vector_id,
            )
            chunks.append(chunk)

            qdrant_points.append({
                'id': vector_id,
                'vector': embedding,
                'payload': {
                    'document_id': str(document.id),
                    'workspace_id': str(document.workspace_id),
                    'chunk_index': i,
                    'content': chunk_info['content'],
                    'filename': document.filename,
                    'section_title': chunk_info.get('section_title', ''),
                },
            })

        # Idempotent store: clear anything a failed earlier attempt left behind, then
        # write. The vector upsert is last inside the transaction, so if it fails the
        # chunk rows roll back and no chunk exists without a vector.
        from django.contrib.postgres.search import SearchVector
        vector_store.delete_by_document(str(document.id))
        with transaction.atomic():
            Chunk.objects.filter(document=document).delete()
            Chunk.objects.bulk_create(chunks)

            # Populate full-text search vectors (bulk_create skips save())
            Chunk.objects.filter(document=document).update(
                search_vector=SearchVector('content', config='english')
            )

            vector_store.upsert_vectors(qdrant_points)

        document.status = DocumentStatus.COMPLETED
        document.chunk_count = len(chunks)
        document.save()

        os.remove(temp_path)
        os.rmdir(temp_dir)

        logger.info(f"Document {document.filename} processed: {len(chunks)} chunks")

    except Document.DoesNotExist:
        logger.error(f"Document {document_id} not found")

    except Exception as exc:
        logger.error(f"Document processing failed: {exc}")
        try:
            document = Document.objects.get(id=document_id)
            document.status = DocumentStatus.FAILED
            document.error_message = str(exc)
            document.save()
        except Document.DoesNotExist:
            pass
        raise self.retry(exc=exc, countdown=60)
