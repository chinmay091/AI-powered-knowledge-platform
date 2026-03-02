import pytest
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from workspace.models import Workspace, WorkspaceMember, Role


@pytest.fixture
def second_user(db):
    """A second user for member management tests."""
    return User.objects.create_user(
        username="seconduser",
        email="second@example.com",
        password="testpass123"
    )


@pytest.fixture
def workspace_with_owner(auth_client, user):
    """Creates a workspace via API and returns (workspace_data, owner_user)."""
    data = {
        "name": "Test Workspace",
        "slug": "test-workspace",
        "description": "A test workspace"
    }
    response = auth_client.post("/api/workspaces/", data, format="json")
    workspace = Workspace.objects.get(slug="test-workspace")
    return workspace


@pytest.fixture
def second_auth_client(second_user):
    """Authenticated client for the second user."""
    client = APIClient()
    refresh = RefreshToken.for_user(second_user)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")
    return client


# =====================================================
# Workspace CRUD Tests
# =====================================================

@pytest.mark.django_db
class TestWorkspaceCreate:

    def test_create_workspace_success(self, auth_client):
        data = {
            "name": "My Workspace",
            "slug": "my-workspace",
            "description": "Test description"
        }
        response = auth_client.post("/api/workspaces/", data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["workspace"]["name"] == "My Workspace"
        assert response.data["workspace"]["slug"] == "my-workspace"

    def test_create_workspace_auto_owner(self, auth_client, user):
        data = {"name": "Owned WS", "slug": "owned-ws"}
        auth_client.post("/api/workspaces/", data, format="json")
        workspace = Workspace.objects.get(slug="owned-ws")
        member = WorkspaceMember.objects.get(workspace=workspace, user=user)
        assert member.role == Role.OWNER

    def test_create_workspace_unauthenticated(self, api_client):
        data = {"name": "Fail WS", "slug": "fail-ws"}
        response = api_client.post("/api/workspaces/", data, format="json")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_create_workspace_duplicate_slug(self, auth_client, workspace_with_owner):
        data = {"name": "Duplicate", "slug": "test-workspace"}
        response = auth_client.post("/api/workspaces/", data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestWorkspaceList:

    def test_list_workspaces_only_member_of(self, auth_client, workspace_with_owner):
        response = auth_client.get("/api/workspaces/")
        assert response.status_code == status.HTTP_200_OK
        slugs = [ws["slug"] for ws in response.data]
        assert "test-workspace" in slugs

    def test_list_workspaces_excludes_non_member(self, second_auth_client, workspace_with_owner):
        response = second_auth_client.get("/api/workspaces/")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 0


@pytest.mark.django_db
class TestWorkspaceDetail:

    def test_get_workspace_by_slug(self, auth_client, workspace_with_owner):
        response = auth_client.get("/api/workspaces/test-workspace/")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["name"] == "Test Workspace"

    def test_get_workspace_not_found(self, auth_client):
        response = auth_client.get("/api/workspaces/nonexistent/")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_update_workspace_by_owner(self, auth_client, workspace_with_owner):
        data = {"name": "Updated Name"}
        response = auth_client.put("/api/workspaces/test-workspace/", data, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["workspace"]["name"] == "Updated Name"

    def test_delete_workspace_by_owner(self, auth_client, workspace_with_owner):
        response = auth_client.delete("/api/workspaces/test-workspace/")
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not Workspace.objects.filter(slug="test-workspace").exists()


# =====================================================
# Workspace Member Tests
# =====================================================

@pytest.mark.django_db
class TestWorkspaceMembers:

    def test_list_members(self, auth_client, workspace_with_owner):
        response = auth_client.get("/api/workspaces/test-workspace/members/")
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1  # just the owner

    def test_add_member(self, auth_client, workspace_with_owner, second_user):
        data = {"username": "seconduser", "role": "MEMBER"}
        response = auth_client.post("/api/workspaces/test-workspace/members/", data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["member"]["username"] == "seconduser"
        assert response.data["member"]["role"] == "MEMBER"

    def test_add_member_non_admin_forbidden(self, second_auth_client, workspace_with_owner, second_user):
        # second_user is not a member, should be forbidden
        data = {"username": "seconduser", "role": "MEMBER"}
        response = second_auth_client.post("/api/workspaces/test-workspace/members/", data, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_remove_member(self, auth_client, workspace_with_owner, second_user):
        # First add the member
        WorkspaceMember.objects.create(
            workspace=workspace_with_owner,
            user=second_user,
            role=Role.MEMBER
        )
        member = WorkspaceMember.objects.get(workspace=workspace_with_owner, user=second_user)
        response = auth_client.delete(f"/api/workspaces/test-workspace/members/{member.id}/")
        assert response.status_code == status.HTTP_204_NO_CONTENT

    def test_remove_member_non_admin_forbidden(self, second_auth_client, workspace_with_owner, user):
        member = WorkspaceMember.objects.get(workspace=workspace_with_owner, user=user)
        response = second_auth_client.delete(f"/api/workspaces/test-workspace/members/{member.id}/")
        assert response.status_code == status.HTTP_403_FORBIDDEN
