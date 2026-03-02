from rest_framework import serializers
from .models import Conversation, Message


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Message
        fields = ['id', 'role', 'content', 'sources', 'tool_name', 'created_at']
        read_only_fields = fields


class ConversationSerializer(serializers.ModelSerializer):
    last_message = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        fields = ['id', 'title', 'last_message', 'created_at', 'updated_at']
        read_only_fields = fields

    def get_last_message(self, obj):
        msg = obj.messages.last()
        return msg.content[:100] if msg else ""


class ChatInputSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=5000)
    workspace_id = serializers.UUIDField()
    conversation_id = serializers.UUIDField(required=False)
