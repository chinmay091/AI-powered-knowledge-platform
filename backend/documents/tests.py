"""Ingestion idempotency and document-API workspace isolation.

Needs the docker-compose services (Postgres, Qdrant, MinIO).
"""
from unittest import mock

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from qdrant_client.models import Filter, FieldCondition, MatchValue
from rest_framework import status

from accounts.models import User
from conftest import client_for
from documents.models import Chunk, Document, DocumentStatus
from documents.storage import StorageClient
from documents.tasks import process_document
from documents.vector_store import VectorStore

# Three markdown sections -> three chunks
TEXT = (
    "# Leave policy\nEmployees get twenty days of paid leave per year.\n\n"
    "# Expenses\nTravel expenses are reimbursed within thirty days.\n\n"
    "# Security\nLaptops must use full disk encryption.\n"
)


def qdrant_points(document_id):
    points, _ = VectorStore().client.scroll(
        collection_name=settings.QDRANT_COLLECTION,
        scroll_filter=Filter(must=[FieldCondition(key="document_id", match=MatchValue(value=str(document_id)))]),
        limit=100,
    )
    return points


def assert_consistent(doc, expected_chunks):
    """Every chunk has exactly one vector and nothing is duplicated."""
    chunks = list(Chunk.objects.filter(document=doc))
    points = qdrant_points(doc.id)
    assert len(chunks) == expected_chunks
    assert len({c.chunk_index for c in chunks}) == expected_chunks
    assert len(points) == expected_chunks
    assert {c.vector_id for c in chunks} == {str(p.id) for p in points}


# =====================================================
# Ingestion retry / idempotency
# =====================================================

@pytest.mark.django_db
class TestIngestionRetry:

    def _upsert_then_fail(self, real_upsert):
        def _fn(store, points):
            real_upsert(store, points)
            raise ConnectionError("lost connection after upsert")
        return _fn

    @pytest.mark.parametrize("failure", ["before_upsert", "after_upsert"])
    def test_retry_after_failure_leaves_no_duplicates_or_orphans(self, user, make_workspace, upload_document, failure):
        ws = make_workspace(user, "ws-retry")
        doc = upload_document(ws, user, TEXT)

        real_upsert = VectorStore.upsert_vectors
        side_effect = (
            ConnectionError("qdrant down") if failure == "before_upsert"
            else self._upsert_then_fail(real_upsert)
        )
        with mock.patch.object(VectorStore, "upsert_vectors", autospec=True, side_effect=side_effect):
            # Called directly, the task's self.retry() re-raises the original error
            with pytest.raises(ConnectionError):
                process_document(str(doc.id))

        doc.refresh_from_db()
        assert doc.status == DocumentStatus.FAILED
        assert Chunk.objects.filter(document=doc).count() == 0  # chunk insert rolled back

        process_document(str(doc.id))  # the retry

        doc.refresh_from_db()
        assert doc.status == DocumentStatus.COMPLETED
        assert doc.chunk_count == 3
        assert_consistent(doc, 3)

    def test_reprocessing_completed_document_is_idempotent(self, user, make_workspace, ingest):
        ws = make_workspace(user, "ws-rerun")
        doc = ingest(ws, user, TEXT)
        first_ids = set(Chunk.objects.filter(document=doc).values_list("vector_id", flat=True))

        process_document(str(doc.id))

        assert_consistent(doc, 3)
        assert set(Chunk.objects.filter(document=doc).values_list("vector_id", flat=True)) == first_ids


# =====================================================
# Workspace isolation: Postgres and MinIO via the documents API
# =====================================================

@pytest.fixture
def two_tenants(make_workspace, ingest):
    """Workspace A (owner alice) with one ingested document; outsider bob owns workspace B."""
    alice = User.objects.create_user(username="alice", email="alice@example.com", password="pass12345")
    bob = User.objects.create_user(username="bob", email="bob@example.com", password="pass12345")
    ws_a = make_workspace(alice, "ws-a")
    ws_b = make_workspace(bob, "ws-b")
    doc_a = ingest(ws_a, alice, TEXT, filename="a-secret.txt")
    return {"alice": alice, "bob": bob, "ws_a": ws_a, "ws_b": ws_b, "doc_a": doc_a}


def minio_count(prefix):
    storage = StorageClient()
    return storage.client.list_objects_v2(Bucket=storage.bucket, Prefix=prefix).get("KeyCount", 0)


@pytest.mark.django_db
class TestDocumentApiIsolation:

    def test_outsider_cannot_list_documents(self, two_tenants):
        bob = client_for(two_tenants["bob"])
        response = bob.get("/api/documents/", {"workspace_id": str(two_tenants["ws_a"].id)})
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_outsider_cannot_read_document(self, two_tenants):
        bob = client_for(two_tenants["bob"])
        response = bob.get(f"/api/documents/{two_tenants['doc_a'].id}/")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_outsider_cannot_read_chunks(self, two_tenants):
        bob = client_for(two_tenants["bob"])
        response = bob.get(f"/api/documents/{two_tenants['doc_a'].id}/chunks/")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_outsider_cannot_delete_document_file_or_vectors(self, two_tenants):
        doc_a = two_tenants["doc_a"]
        bob = client_for(two_tenants["bob"])
        response = bob.delete(f"/api/documents/{doc_a.id}/")
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert Document.objects.filter(id=doc_a.id).exists()
        assert minio_count(doc_a.file_key) == 1
        assert len(qdrant_points(doc_a.id)) == 3

    def test_member_can_read_chunks(self, two_tenants):
        alice = client_for(two_tenants["alice"])
        response = alice.get(f"/api/documents/{two_tenants['doc_a'].id}/chunks/")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 3

    def test_outsider_cannot_upload_into_workspace(self, two_tenants):
        bob = client_for(two_tenants["bob"])
        upload = SimpleUploadedFile("evil.txt", b"injected", content_type="text/plain")
        with mock.patch("documents.views.process_document") as task:
            response = bob.post(
                "/api/documents/upload/",
                {"file": upload, "workspace_id": str(two_tenants["ws_a"].id)},
                format="multipart",
            )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        task.delay.assert_not_called()
        assert minio_count(f"{two_tenants['ws_a'].id}/") == 1  # only alice's original file
        assert Document.objects.filter(workspace=two_tenants["ws_a"]).count() == 1

    def test_minio_keys_are_prefixed_by_workspace(self, two_tenants):
        doc_a = two_tenants["doc_a"]
        alice = client_for(two_tenants["alice"])
        upload = SimpleUploadedFile("b.txt", b"hello", content_type="text/plain")
        with mock.patch("documents.views.process_document"):
            response = alice.post(
                "/api/documents/upload/",
                {"file": upload, "workspace_id": str(two_tenants["ws_a"].id)},
                format="multipart",
            )
        assert response.status_code == status.HTTP_201_CREATED
        new_key = Document.objects.exclude(id=doc_a.id).get().file_key
        assert new_key.startswith(f"{two_tenants['ws_a'].id}/")
        assert minio_count(new_key) == 1


# =====================================================
# Chunk size limit (no services needed)
# =====================================================

class TestChunkSizeLimit:
    MAX = 1500

    @pytest.fixture
    def chunker(self):
        from documents.chunkers import StructureAwareChunker
        return StructureAwareChunker(max_chunk_size=self.MAX, chunk_overlap=200)

    def assert_within_limit(self, chunks, text):
        assert chunks
        for c in chunks:
            assert len(c["content"]) <= self.MAX
            assert 0 <= c["char_start"] <= c["char_end"] <= len(text)
        assert [c["chunk_index"] for c in chunks] == list(range(len(chunks)))

    def test_single_long_paragraph_is_split(self, chunker):
        sentences = [f"Sentence {i} talks about index funds and fees." for i in range(150)]
        text = " ".join(sentences)
        chunks = chunker.chunk(text)
        self.assert_within_limit(chunks, text)
        joined = " ".join(c["content"] for c in chunks)
        assert all(s in joined for s in sentences)

    def test_word_without_spaces_longer_than_limit_is_split(self, chunker):
        text = "x" * 4000
        self.assert_within_limit(chunker.chunk(text), text)

    def test_large_table_split_by_rows_with_header(self, chunker):
        header = "| post_id | text |\n| --- | --- |"
        rows = [f"| {i} | row {i} about dividend tax and brokerage accounts |" for i in range(200)]
        text = header + "\n" + "\n".join(rows)
        chunks = chunker.chunk(text)
        self.assert_within_limit(chunks, text)
        assert len(chunks) > 1
        assert all(c["content"].startswith(header) for c in chunks)
        assert sum(c["content"].count("| row ") for c in chunks) == len(rows)

    def test_table_row_longer_than_limit_is_split(self, chunker):
        header = "| post_id | text |\n| --- | --- |"
        text = header + "\n| 1 | " + "A long answer sentence. " * 150 + "|"
        self.assert_within_limit(chunker.chunk(text), text)

    def test_overlap_paragraph_does_not_push_chunk_over_limit(self, chunker):
        long_para = " ".join(["word"] * 290)  # 1,449 chars
        text = "a" * 1000 + "\n\n" + "short overlap paragraph " * 4 + "\n\n" + long_para
        self.assert_within_limit(chunker.chunk(text), text)

    def test_small_text_stays_one_chunk(self, chunker):
        text = "# Title\nA short section."
        chunks = chunker.chunk(text)
        assert len(chunks) == 1 and chunks[0]["content"] == text
