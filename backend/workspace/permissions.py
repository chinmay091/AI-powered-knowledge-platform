from rest_framework.permissions import BasePermission
from .models import WorkspaceMember, Role


class IsWorkspaceMember(BasePermission):
    """Allow access only to members of the workspace."""

    def has_object_permission(self, request, view, workspace):
        return WorkspaceMember.objects.filter(
            workspace=workspace,
            user=request.user
        ).exists()


class IsWorkspaceAdmin(BasePermission):
    """Allow access only to Admins and Owners of the workspace."""

    def has_object_permission(self, request, view, workspace):
        return WorkspaceMember.objects.filter(
            workspace=workspace,
            user=request.user,
            role__in=[Role.OWNER, Role.ADMIN]
        ).exists()


class IsWorkspaceOwner(BasePermission):
    """Allow access only to Owners of the workspace."""

    def has_object_permission(self, request, view, workspace):
        return WorkspaceMember.objects.filter(
            workspace=workspace,
            user=request.user,
            role=Role.OWNER
        ).exists()
