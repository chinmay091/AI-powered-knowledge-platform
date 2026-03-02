import pytest
from django.urls import reverse
from rest_framework import status


# =====================================================
# Registration Tests
# =====================================================

@pytest.mark.django_db
class TestRegistration:
    url = "/api/auth/register/"

    def test_register_success(self, api_client):
        data = {
            "username": "newuser",
            "email": "new@example.com",
            "password": "strongpass123"
        }
        response = api_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["message"] == "User created"
        assert response.data["user"]["username"] == "newuser"
        assert response.data["user"]["email"] == "new@example.com"
        assert "token" in response.data
        assert "access" in response.data["token"]
        assert "refresh" in response.data["token"]

    def test_register_duplicate_username(self, api_client, user):
        data = {
            "username": "testuser",  # same as fixture user
            "email": "different@example.com",
            "password": "strongpass123"
        }
        response = api_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_register_duplicate_email(self, api_client, user):
        data = {
            "username": "differentuser",
            "email": "test@example.com",  # same as fixture user
            "password": "strongpass123"
        }
        response = api_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_register_missing_fields(self, api_client):
        response = api_client.post(self.url, {}, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_register_no_password(self, api_client):
        data = {"username": "nopass", "email": "nopass@example.com"}
        response = api_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST


# =====================================================
# Login Tests
# =====================================================

@pytest.mark.django_db
class TestLogin:
    url = "/api/auth/login/"

    def test_login_success(self, api_client, user):
        data = {"username": "testuser", "password": "testpass123"}
        response = api_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["message"] == "User logged in"
        assert "token" in response.data
        assert "access" in response.data["token"]
        assert "refresh" in response.data["token"]

    def test_login_wrong_password(self, api_client, user):
        data = {"username": "testuser", "password": "wrongpassword"}
        response = api_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_login_nonexistent_user(self, api_client):
        data = {"username": "ghost", "password": "doesntmatter"}
        response = api_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_login_missing_fields(self, api_client):
        response = api_client.post(self.url, {}, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST


# =====================================================
# Logout Tests
# =====================================================

@pytest.mark.django_db
class TestLogout:
    url = "/api/auth/logout/"

    def test_logout_success(self, auth_client, auth_tokens):
        data = {"refresh": auth_tokens["refresh"]}
        response = auth_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["message"] == "User logged out"

    def test_logout_invalid_token(self, auth_client):
        data = {"refresh": "invalid-token-string"}
        response = auth_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_logout_unauthenticated(self, api_client, auth_tokens):
        data = {"refresh": auth_tokens["refresh"]}
        response = api_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


# =====================================================
# Token Refresh Tests
# =====================================================

@pytest.mark.django_db
class TestTokenRefresh:
    url = "/api/auth/refresh/"

    def test_refresh_success(self, api_client, auth_tokens):
        data = {"refresh": auth_tokens["refresh"]}
        response = api_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert "token" in response.data
        assert "access" in response.data["token"]

    def test_refresh_invalid_token(self, api_client):
        data = {"refresh": "invalid-token-string"}
        response = api_client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST


# =====================================================
# Profile (/me/) Tests
# =====================================================

@pytest.mark.django_db
class TestProfile:
    url = "/api/auth/me/"

    def test_me_authenticated(self, auth_client, user):
        response = auth_client.get(self.url)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["user"]["username"] == "testuser"
        assert response.data["user"]["email"] == "test@example.com"
        assert "id" in response.data["user"]

    def test_me_unauthenticated(self, api_client):
        response = api_client.get(self.url)
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
