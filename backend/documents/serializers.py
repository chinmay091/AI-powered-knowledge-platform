import os
from rest_framework import serializers
from .models import Document, Chunk


class DocumentUploadSerializer(serializers.Serializer):
    """Handles file upload validation."""
    file = serializers.FileField()
    workspace_id = serializers.UUIDField()

    ALLOWED_EXTENSIONS = ['.pdf', '.txt', '.md', '.docx']
    MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB

    def validate_file(self, value):
        ext = os.path.splitext(value.name)[1].lower()
        if ext not in self.ALLOWED_EXTENSIONS:
            raise serializers.ValidationError(
                f"Unsupported file type '{ext}'. Allowed: {', '.join(self.ALLOWED_EXTENSIONS)}"
            )
        if value.size > self.MAX_FILE_SIZE:
            raise serializers.ValidationError(
                f"File too large. Maximum size is {self.MAX_FILE_SIZE // (1024*1024)} MB"
            )
        return value


class DocumentSerializer(serializers.ModelSerializer):
    workspace_id = serializers.UUIDField(source='workspace.id', read_only=True)

    class Meta:
        model = Document
        fields = [
            'id', 'workspace_id', 'filename', 'file_type',
            'file_size', 'status', 'chunk_count', 'error_message',
            'created_at', 'updated_at'
        ]
        read_only_fields = fields


class ChunkSerializer(serializers.ModelSerializer):
    class Meta:
        model = Chunk
        fields = ['id', 'chunk_index', 'content', 'page_number', 'char_start', 'char_end', 'created_at']
        read_only_fields = fields
