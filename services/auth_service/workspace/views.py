from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.shortcuts import get_object_or_404

from .serializers import WorkspaceSerializer, WorkspaceMemberSerializer, AddMemberSerializer
from .models import Workspace, WorkspaceMember
from .permissions import IsWorkspaceOwner, IsWorkspaceAdmin
from accounts.models import User


class WorkspaceListView(APIView):
    """GET: list user's workspaces, POST: create workspace"""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        workspaces = Workspace.objects.filter(
            id__in=WorkspaceMember.objects.filter(user=request.user).values_list('workspace_id', flat=True)
        )
        serializer = WorkspaceSerializer(workspaces, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = WorkspaceSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            workspace = serializer.save()
            return Response({
                "message": "Workspace created",
                "workspace": WorkspaceSerializer(workspace).data
            }, status=status.HTTP_201_CREATED)
        return Response({
            "message": "Workspace not created",
            "error": serializer.errors
        }, status=status.HTTP_400_BAD_REQUEST)


class WorkspaceDetailView(APIView):
    """GET, PUT, DELETE for a single workspace by slug"""
    permission_classes = [IsAuthenticated]

    def get_workspace(self, slug):
        return get_object_or_404(Workspace, slug=slug)

    def get(self, request, slug):
        workspace = self.get_workspace(slug)
        serializer = WorkspaceSerializer(workspace)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def put(self, request, slug):
        workspace = self.get_workspace(slug)
        self.check_object_permissions(request, workspace)
        serializer = WorkspaceSerializer(workspace, data=request.data, context={'request': request}, partial=True)
        if serializer.is_valid():
            serializer.save()
            return Response({
                "message": "Workspace updated",
                "workspace": serializer.data
            }, status=status.HTTP_200_OK)
        return Response({
            "message": "Workspace not updated",
            "error": serializer.errors
        }, status=status.HTTP_400_BAD_REQUEST)

    def delete(self, request, slug):
        workspace = self.get_workspace(slug)
        self.check_object_permissions(request, workspace)
        workspace.delete()
        return Response({
            "message": "Workspace deleted"
        }, status=status.HTTP_204_NO_CONTENT)

    def get_permissions(self):
        if self.request.method == 'DELETE':
            return [IsAuthenticated(), IsWorkspaceOwner()]
        elif self.request.method == 'PUT':
            return [IsAuthenticated(), IsWorkspaceAdmin()]
        return [IsAuthenticated()]


class WorkspaceMemberListView(APIView):
    """GET: list members, POST: add member"""
    permission_classes = [IsAuthenticated]

    def get(self, request, slug):
        workspace = get_object_or_404(Workspace, slug=slug)
        members = WorkspaceMember.objects.filter(workspace=workspace)
        serializer = WorkspaceMemberSerializer(members, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request, slug):
        workspace = get_object_or_404(Workspace, slug=slug)
        # Check that the requester is Admin or Owner
        if not IsWorkspaceAdmin().has_object_permission(request, self, workspace):
            return Response({"message": "Only admins and owners can add members"}, status=status.HTTP_403_FORBIDDEN)
        serializer = AddMemberSerializer(data=request.data)
        if serializer.is_valid():
            user = get_object_or_404(User, username=serializer.validated_data['username'])
            member = WorkspaceMember.objects.create(
                workspace=workspace,
                user=user,
                role=serializer.validated_data['role']
            )
            return Response({
                "message": "Member added",
                "member": WorkspaceMemberSerializer(member).data
            }, status=status.HTTP_201_CREATED)
        return Response({
            "message": "Member not added",
            "error": serializer.errors
        }, status=status.HTTP_400_BAD_REQUEST)


class WorkspaceMemberDetailView(APIView):
    """DELETE: remove a member"""
    permission_classes = [IsAuthenticated]

    def delete(self, request, slug, member_id):
        workspace = get_object_or_404(Workspace, slug=slug)
        # Check that the requester is Admin or Owner
        if not IsWorkspaceAdmin().has_object_permission(request, self, workspace):
            return Response({"message": "Only admins and owners can remove members"}, status=status.HTTP_403_FORBIDDEN)
        member = get_object_or_404(WorkspaceMember, workspace=workspace, id=member_id)
        member.delete()
        return Response({
            "message": "Member removed"
        }, status=status.HTTP_204_NO_CONTENT)
