from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.shortcuts import get_object_or_404

from .models import Conversation, Message
from .serializers import ChatInputSerializer, ConversationSerializer, MessageSerializer
from .agent import Agent
from workspace.models import Workspace, WorkspaceMember


class ChatView(APIView):
    """POST: Send a message and get an agent response."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ChatInputSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({"message": "Invalid input", "errors": serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        user_message = serializer.validated_data['message']
        workspace_id = str(serializer.validated_data['workspace_id'])
        conversation_id = serializer.validated_data.get('conversation_id')

        # Verify workspace membership
        workspace = get_object_or_404(Workspace, id=workspace_id)
        if not WorkspaceMember.objects.filter(workspace=workspace, user=request.user).exists():
            return Response({"message": "Not a member of this workspace"}, status=status.HTTP_403_FORBIDDEN)

        # Get or create conversation
        if conversation_id:
            conversation = get_object_or_404(Conversation, id=conversation_id, user=request.user)
        else:
            conversation = Conversation.objects.create(
                workspace=workspace,
                user=request.user,
                title=user_message[:100],
            )

        # Save user message
        Message.objects.create(conversation=conversation, role=Message.Role.USER, content=user_message)

        # Build conversation history for the agent
        history = list(
            conversation.messages.values('role', 'content').exclude(role=Message.Role.TOOL)
        )

        # Run the agent
        agent = Agent()
        result = agent.run(history, workspace_id)

        # Save assistant response
        assistant_msg = Message.objects.create(
            conversation=conversation,
            role=Message.Role.ASSISTANT,
            content=result['content'],
            sources=result['sources'],
        )

        # Update conversation title from first user message
        conversation.save()  # triggers updated_at

        return Response({
            "conversation_id": str(conversation.id),
            "message": MessageSerializer(assistant_msg).data,
            "tool_used": result['tool_used'],
            "confidence": result.get('confidence', 1.0),
            "validation": result.get('validation', {}),
        }, status=status.HTTP_200_OK)


class ConversationListView(APIView):
    """GET: List user's conversations in a workspace."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        workspace_id = request.query_params.get('workspace_id')
        if not workspace_id:
            return Response({"message": "workspace_id required"}, status=status.HTTP_400_BAD_REQUEST)

        conversations = Conversation.objects.filter(workspace_id=workspace_id, user=request.user)
        serializer = ConversationSerializer(conversations, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class ConversationDetailView(APIView):
    """GET: Full conversation history."""
    permission_classes = [IsAuthenticated]

    def get(self, request, conversation_id):
        conversation = get_object_or_404(Conversation, id=conversation_id, user=request.user)
        messages = conversation.messages.all()
        return Response({
            "conversation": ConversationSerializer(conversation).data,
            "messages": MessageSerializer(messages, many=True).data,
        }, status=status.HTTP_200_OK)
