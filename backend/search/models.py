import uuid
from django.db import models
from django.conf import settings


class QueryLog(models.Model):
    """Logs every query for analysis and evaluation."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey('workspace.Workspace', on_delete=models.CASCADE, related_name='queries')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    question = models.TextField()
    retrieved_chunks = models.JSONField(default=list)
    context_text = models.TextField(blank=True, default='')
    answer = models.TextField(blank=True, default='')
    sources = models.JSONField(default=list)

    retrieval_time_ms = models.IntegerField(default=0)
    generation_time_ms = models.IntegerField(default=0)
    total_time_ms = models.IntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Query: {self.question[:50]}..."
