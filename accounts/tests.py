from django.test import TestCase

# Create your tests here.

from rest_framework.test import APIClient, APITestCase

from accounts.models import User


class AccountAPITests(APITestCase):
    def test_registration_creates_user_wallet_and_jwt_pair(self):
        response = self.client.post("/api/auth/register/", {
            "username": "new-customer",
            "email": "customer@example.com",
            "password": "strong-password-123",
            "role": "PROVIDER",
        }, format="json")

        self.assertEqual(response.status_code, 201)
        user = User.objects.get(username="new-customer")
        self.assertEqual(user.role, User.Role.USER)
        self.assertTrue(user.check_password("strong-password-123"))
        self.assertTrue(hasattr(user, "wallet"))
        self.assertTrue(response.data["access"])
        self.assertTrue(response.data["refresh"])
        self.assertEqual(response.data["user"]["role"], User.Role.USER)

        authenticated_client = APIClient()
        authenticated_client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        wallet_response = authenticated_client.get("/api/wallet/")
        self.assertEqual(wallet_response.status_code, 200)
        self.assertEqual(wallet_response.data["balance"], "0.00")

    def test_registration_requires_valid_unique_credentials(self):
        first = self.client.post("/api/auth/register/", {
            "username": "same-name", "password": "valid-password-123",
        }, format="json")
        duplicate = self.client.post("/api/auth/register/", {
            "username": "same-name", "password": "another-password-123",
        }, format="json")
        short_password = self.client.post("/api/auth/register/", {
            "username": "short-password", "password": "short",
        }, format="json")

        self.assertEqual(first.status_code, 201)
        self.assertEqual(duplicate.status_code, 400)
        self.assertEqual(short_password.status_code, 400)

    def test_login_returns_jwt_pair_refreshes_access_and_rejects_bad_password(self):
        User.objects.create_user(username="login-user", password="correct-password-123")
        login = self.client.post("/api/auth/login/", {
            "username": "login-user", "password": "correct-password-123",
        }, format="json")
        invalid = self.client.post("/api/auth/login/", {
            "username": "login-user", "password": "wrong-password",
        }, format="json")

        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.data["user"]["role"], User.Role.USER)
        self.assertTrue(login.data["access"])
        self.assertTrue(login.data["refresh"])
        refreshed = self.client.post("/api/auth/refresh/", {"refresh": login.data["refresh"]}, format="json")
        self.assertEqual(refreshed.status_code, 200)
        self.assertTrue(refreshed.data["access"])
        self.assertEqual(invalid.status_code, 401)
