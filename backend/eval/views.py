from django.db.models import Avg, Count, Q
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.shortcuts import get_object_or_404

from .models import Feedback
from .serializers import FeedbackSerializer
from search.models import QueryLog
from workspace.models import Workspace, WorkspaceMember


class FeedbackView(APIView):
    """POST: Submit feedback on a query response."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = FeedbackSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({"message": "Invalid feedback", "errors": serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        # Verify the query exists and user has access
        query = get_object_or_404(QueryLog, id=serializer.validated_data['query'].id)
        if not WorkspaceMember.objects.filter(workspace=query.workspace, user=request.user).exists():
            return Response({"message": "Not a member of this workspace"}, status=status.HTTP_403_FORBIDDEN)

        serializer.save(user=request.user)
        return Response({"message": "Feedback submitted", "feedback": serializer.data}, status=status.HTTP_201_CREATED)


class QueryFeedbackView(APIView):
    """GET: Get all feedback for a specific query."""
    permission_classes = [IsAuthenticated]

    def get(self, request, query_id):
        query = get_object_or_404(QueryLog, id=query_id)
        if not WorkspaceMember.objects.filter(workspace=query.workspace, user=request.user).exists():
            return Response({"message": "Not a member of this workspace"}, status=status.HTTP_403_FORBIDDEN)
        feedback = Feedback.objects.filter(query=query)
        serializer = FeedbackSerializer(feedback, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class AnalyticsView(APIView):
    """GET: Workspace-level analytics on queries and feedback."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        workspace_id = request.query_params.get('workspace_id')
        if not workspace_id:
            return Response({"message": "workspace_id required"}, status=status.HTTP_400_BAD_REQUEST)

        workspace = get_object_or_404(Workspace, id=workspace_id)
        if not WorkspaceMember.objects.filter(workspace=workspace, user=request.user).exists():
            return Response({"message": "Not a member of this workspace"}, status=status.HTTP_403_FORBIDDEN)

        queries = QueryLog.objects.filter(workspace=workspace)
        feedback = Feedback.objects.filter(query__workspace=workspace)

        query_stats = queries.aggregate(
            total=Count('id'),
            avg_retrieval=Avg('retrieval_time_ms'),
            avg_generation=Avg('generation_time_ms'),
            avg_total=Avg('total_time_ms'),
        )

        feedback_stats = feedback.aggregate(
            total=Count('id'),
            avg_rating=Avg('rating'),
            helpful_count=Count('id', filter=Q(is_helpful=True)),
        )

        helpful_pct = None
        if feedback_stats['total'] > 0:
            helpful_pct = round(feedback_stats['helpful_count'] / feedback_stats['total'] * 100, 1)

        return Response({
            "total_queries": query_stats['total'],
            "total_feedback": feedback_stats['total'],
            "avg_rating": round(feedback_stats['avg_rating'], 2) if feedback_stats['avg_rating'] else None,
            "avg_retrieval_ms": round(query_stats['avg_retrieval'], 1) if query_stats['avg_retrieval'] else None,
            "avg_generation_ms": round(query_stats['avg_generation'], 1) if query_stats['avg_generation'] else None,
            "avg_total_ms": round(query_stats['avg_total'], 1) if query_stats['avg_total'] else None,
            "helpful_pct": helpful_pct,
        }, status=status.HTTP_200_OK)
