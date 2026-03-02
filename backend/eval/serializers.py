from rest_framework import serializers
from .models import Feedback


class FeedbackSerializer(serializers.ModelSerializer):
    class Meta:
        model = Feedback
        fields = ['id', 'query', 'rating', 'is_helpful', 'comment', 'created_at']
        read_only_fields = ['id', 'created_at']


class AnalyticsSerializer(serializers.Serializer):
    """Response shape for workspace analytics."""
    total_queries = serializers.IntegerField()
    total_feedback = serializers.IntegerField()
    avg_rating = serializers.FloatField(allow_null=True)
    avg_retrieval_ms = serializers.FloatField(allow_null=True)
    avg_generation_ms = serializers.FloatField(allow_null=True)
    avg_total_ms = serializers.FloatField(allow_null=True)
    helpful_pct = serializers.FloatField(allow_null=True)
