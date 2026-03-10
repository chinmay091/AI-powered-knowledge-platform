import uuid
from django.db import models
from django.conf import settings
from django.contrib.postgres.search import SearchVectorField
from django.contrib.postgres.indexes import GinIndex


class DocumentStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending'
    PROCESSING = 'PROCESSING', 'Processing'
    COMPLETED = 'COMPLETED', 'Completed'
    FAILED = 'FAILED', 'Failed'


class Document(models.Model):
    """Represents an uploaded document in a workspace."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey('workspace.Workspace', on_delete=models.CASCADE, related_name='documents')
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='documents')

    # File metadata
    filename = models.CharField(max_length=500)
    file_type = models.CharField(max_length=20)
    file_size = models.BigIntegerField(default=0)
    file_key = models.CharField(max_length=1000, help_text="S3/MinIO object key")

    # Processing state
    status = models.CharField(
        max_length=20,
        choices=DocumentStatus.choices,
        default=DocumentStatus.PENDING
    )
    chunk_count = models.IntegerField(default=0)
    error_message = models.TextField(blank=True, default='')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.filename} ({self.status})"


class Chunk(models.Model):
    """A chunk of text extracted from a document."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name='chunks')

    content = models.TextField()
    chunk_index = models.IntegerField()
    section_title = models.CharField(max_length=500, blank=True, default='')
    page_number = models.IntegerField(null=True, blank=True)
    char_start = models.IntegerField(null=True, blank=True)
    char_end = models.IntegerField(null=True, blank=True)
    vector_id = models.CharField(max_length=100, blank=True, default='')

    # Full-text search vector (auto-populated on save)
    search_vector = SearchVectorField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['chunk_index']
        unique_together = ['document', 'chunk_index']
        indexes = [
            GinIndex(fields=['search_vector'], name='chunk_search_vector_idx'),
        ]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Update the search vector after saving
        from django.contrib.postgres.search import SearchVector
        Chunk.objects.filter(pk=self.pk).update(
            search_vector=SearchVector('content', config='english')
        )

    def __str__(self):
        return f"Chunk {self.chunk_index} of {self.document.filename}"
