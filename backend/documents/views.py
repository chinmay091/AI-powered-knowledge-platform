import os
import uuid

from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.shortcuts import get_object_or_404

from .models import Document, Chunk
from .serializers import DocumentUploadSerializer, DocumentSerializer, ChunkSerializer
from .storage import StorageClient
from .tasks import process_document
from workspace.models import Workspace, WorkspaceMember


class DocumentUploadView(APIView):
    """POST: Upload a document and trigger async processing."""
    parser_classes = [MultiPartParser]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = DocumentUploadSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({
                "message": "Invalid upload",
                "errors": serializer.errors
            }, status=status.HTTP_400_BAD_REQUEST)

        file = serializer.validated_data['file']
        workspace_id = serializer.validated_data['workspace_id']

        # Verify user is a member of this workspace
        workspace = get_object_or_404(Workspace, id=workspace_id)
        if not WorkspaceMember.objects.filter(workspace=workspace, user=request.user).exists():
            return Response({"message": "Not a member of this workspace"}, status=status.HTTP_403_FORBIDDEN)

        # Generate a unique key for MinIO storage
        ext = os.path.splitext(file.name)[1].lower()
        file_key = f"{workspace_id}/{uuid.uuid4()}{ext}"

        # Upload to MinIO
        storage = StorageClient()
        storage.upload_file(file, file_key, content_type=file.content_type)

        # Create document record
        document = Document.objects.create(
            workspace=workspace,
            uploaded_by=request.user,
            filename=file.name,
            file_type=ext.lstrip('.'),
            file_size=file.size,
            file_key=file_key,
        )

        # Trigger async processing
        process_document.delay(str(document.id))

        return Response({
            "message": "Document uploaded, processing started",
            "document": DocumentSerializer(document).data
        }, status=status.HTTP_201_CREATED)


class DocumentListView(APIView):
    """GET: List documents for a workspace the user belongs to."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        workspace_id = request.query_params.get('workspace_id')
        if not workspace_id:
            return Response({"message": "workspace_id query parameter is required"}, status=status.HTTP_400_BAD_REQUEST)

        # Verify membership
        workspace = get_object_or_404(Workspace, id=workspace_id)
        if not WorkspaceMember.objects.filter(workspace=workspace, user=request.user).exists():
            return Response({"message": "Not a member of this workspace"}, status=status.HTTP_403_FORBIDDEN)

        documents = Document.objects.filter(workspace=workspace)
        serializer = DocumentSerializer(documents, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class DocumentDetailView(APIView):
    """GET: Get document details. DELETE: Delete a document."""
    permission_classes = [IsAuthenticated]

    def get(self, request, document_id):
        document = get_object_or_404(Document, id=document_id)
        if not WorkspaceMember.objects.filter(workspace=document.workspace, user=request.user).exists():
            return Response({"message": "Not a member of this workspace"}, status=status.HTTP_403_FORBIDDEN)
        return Response(DocumentSerializer(document).data, status=status.HTTP_200_OK)

    def delete(self, request, document_id):
        document = get_object_or_404(Document, id=document_id)
        if not WorkspaceMember.objects.filter(workspace=document.workspace, user=request.user).exists():
            return Response({"message": "Not a member of this workspace"}, status=status.HTTP_403_FORBIDDEN)

        # Delete file from MinIO
        try:
            storage = StorageClient()
            storage.delete_file(document.file_key)
        except Exception:
            pass

        # Delete vectors from Qdrant
        try:
            from .vector_store import VectorStore
            vector_store = VectorStore()
            vector_store.delete_by_document(str(document.id))
        except Exception:
            pass

        document.delete()
        return Response({"message": "Document deleted"}, status=status.HTTP_204_NO_CONTENT)


class DocumentChunksView(APIView):
    """GET: List all chunks for a document."""
    permission_classes = [IsAuthenticated]

    def get(self, request, document_id):
        document = get_object_or_404(Document, id=document_id)
        if not WorkspaceMember.objects.filter(workspace=document.workspace, user=request.user).exists():
            return Response({"message": "Not a member of this workspace"}, status=status.HTTP_403_FORBIDDEN)
        chunks = Chunk.objects.filter(document=document)
        serializer = ChunkSerializer(chunks, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)
