"""Shared pytest fixtures.

Tests that touch Qdrant or MinIO need the docker-compose services running. Each such
test gets its own throwaway Qdrant collection and MinIO bucket (see `isolated_stores`).
"""
import io
import uuid

import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from workspace.models import Workspace, WorkspaceMember, Role


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user(db):
    return User.objects.create_user(username="testuser", email="test@example.com", password="testpass123")


@pytest.fixture
def auth_tokens(user):
    refresh = RefreshToken.for_user(user)
    return {"refresh": str(refresh), "access": str(refresh.access_token)}


@pytest.fixture
def auth_client(auth_tokens):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {auth_tokens['access']}")
    return client


def client_for(user):
    """APIClient authenticated as `user`."""
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {RefreshToken.for_user(user).access_token}")
    return client


@pytest.fixture
def make_workspace(db):
    """Create a workspace owned by `owner`."""
    def _make(owner, slug):
        ws = Workspace.objects.create(name=slug, slug=slug, created_by=owner, updated_by=owner)
        WorkspaceMember.objects.create(workspace=ws, user=owner, role=Role.OWNER)
        return ws
    return _make


@pytest.fixture
def isolated_stores(settings):
    """Point Qdrant and MinIO at a fresh collection and bucket; delete both afterwards."""
    from documents.storage import StorageClient
    from documents.vector_store import VectorStore

    suffix = uuid.uuid4().hex[:8]
    settings.QDRANT_COLLECTION = f"test_{suffix}"
    settings.MINIO_BUCKET_NAME = f"test-{suffix}"
    yield

    VectorStore().client.delete_collection(settings.QDRANT_COLLECTION)
    storage = StorageClient()
    for obj in storage.client.list_objects_v2(Bucket=storage.bucket).get("Contents", []):
        storage.delete_file(obj["Key"])
    storage.client.delete_bucket(Bucket=storage.bucket)


@pytest.fixture
def upload_document(isolated_stores):
    """Store `text` in MinIO the way the upload view does and create its Document row."""
    from documents.models import Document
    from documents.storage import StorageClient

    def _upload(workspace, user, text, filename="notes.txt"):
        file_key = f"{workspace.id}/{uuid.uuid4()}.txt"
        StorageClient().upload_file(io.BytesIO(text.encode()), file_key, content_type="text/plain")
        return Document.objects.create(
            workspace=workspace, uploaded_by=user, filename=filename,
            file_type="txt", file_size=len(text), file_key=file_key,
        )
    return _upload


@pytest.fixture
def ingest(upload_document):
    """Upload `text` and run the real ingestion task on it."""
    from documents.tasks import process_document

    def _ingest(workspace, user, text, filename="notes.txt"):
        doc = upload_document(workspace, user, text, filename)
        process_document(str(doc.id))
        doc.refresh_from_db()
        return doc
    return _ingest
