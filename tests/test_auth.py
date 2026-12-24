import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.auth import require_user
from backend.main import app


class AuthenticationBoundaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.previous_override = app.dependency_overrides.pop(require_user, None)
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()
        app.dependency_overrides.pop(require_user, None)
        if self.previous_override is not None:
            app.dependency_overrides[require_user] = self.previous_override

    def test_private_endpoints_reject_requests_without_a_session(self) -> None:
        for path in ("/api/wardrobe", "/api/outfits", "/api/stylist/favorites"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 401)

    @patch("backend.auth.verify_neon_token", side_effect=ValueError("invalid token"))
    def test_private_endpoints_reject_invalid_bearer_tokens(self, verify_token) -> None:
        response = self.client.get(
            "/api/wardrobe",
            headers={"Authorization": "Bearer not-a-valid-session"},
        )

        self.assertEqual(response.status_code, 401)
        self.assertIn("session is invalid", response.json()["detail"].lower())
        verify_token.assert_called_once_with("not-a-valid-session")

    def test_auth_proxy_keeps_neon_session_cookie_on_vestra_origin(self) -> None:
        import httpx

        class FakeAsyncClient:
            def __init__(self, *args, **kwargs) -> None:
                self.request_args = None

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, traceback):
                return False

            async def request(self, method, url, headers, content):
                self.request_args = (method, url, headers, content)
                return httpx.Response(
                    200,
                    headers=[
                        ("content-type", "application/json"),
                        (
                            "set-cookie",
                            "session=preview; Domain=neonauth.example; "
                            "Path=/neondb/auth; Secure; HttpOnly; SameSite=None",
                        ),
                    ],
                    content=b'{"user":null}',
                )

        fake_client = FakeAsyncClient()
        with patch.dict(
            "os.environ",
            {"NEON_AUTH_BASE_URL": "https://neonauth.example/neondb/auth"},
        ), patch("backend.main.httpx.AsyncClient", return_value=fake_client):
            response = self.client.get(
                "/api/auth/get-session",
                headers={
                    "Origin": "https://vestra.example",
                    "Cookie": "existing=1",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"user": None})
        self.assertIsNotNone(fake_client.request_args)
        method, url, headers, _ = fake_client.request_args
        self.assertEqual(method, "GET")
        self.assertEqual(url, "https://neonauth.example/neondb/auth/get-session")
        self.assertEqual(headers["origin"], "https://vestra.example")
        self.assertEqual(headers["cookie"], "existing=1")
        cookie = response.headers["set-cookie"]
        self.assertNotIn("Domain=", cookie)
        self.assertIn("Path=/api/auth", cookie)

    def test_health_endpoint_remains_public(self) -> None:
        response = self.client.get("/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")


if __name__ == "__main__":
    unittest.main()
