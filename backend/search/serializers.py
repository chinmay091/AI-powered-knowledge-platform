from rest_framework import serializers


class QuerySerializer(serializers.Serializer):
    """Validates incoming query requests."""
    question = serializers.CharField(max_length=2000)
    workspace_id = serializers.UUIDField()
    top_k = serializers.IntegerField(required=False, min_value=1, max_value=20, default=5)


class QueryResponseSerializer(serializers.Serializer):
    """Shapes the query response."""
    answer = serializers.CharField()
    sources = serializers.ListField(child=serializers.DictField())
    timing = serializers.DictField()
