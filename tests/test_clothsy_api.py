import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.clothsy import ClothsyError, ClothsyNotConfiguredError


class FailingClothsyService:
    def __init__(self, error: ClothsyError) -> None:
        self.error = error

    async def __aenter__(self) -> "FailingClothsyService":
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def create_try_on(self, **_: object) -> None:
        raise self.error


class ClothsyApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.environment = patch.dict("os.environ", {"VESTRA_TRYON_TOKEN": ""})
        self.environment.start()
        self.client = TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            client=("127.0.0.1", 50000),
        )
        from backend.main import _tryon_attempts

        _tryon_attempts.clear()
        self.person = ("person.jpg", b"\xff\xd8\xffperson", "image/jpeg")
        self.garment = ("garment.jpg", b"\xff\xd8\xffgarment", "image/jpeg")
        self.data = {"consent": "true"}

    def tearDown(self) -> None:
        self.client.close()
        self.environment.stop()

    def post_try_on(self, client: TestClient | None = None, headers: dict[str, str] | None = None):
        return (client or self.client).post(
            "/api/try-on",
            files={"person_image": self.person, "garment_image": self.garment},
            data=self.data,
            headers=headers,
        )

    def test_provider_error_response_uses_only_safe_message_and_code(self) -> None:
        sensitive_marker = "private-provider-token-data"
        service = FailingClothsyService(ClothsyError(sensitive_marker, code="RATE_LIMITED"))

        with patch("backend.main.ClothsyService", return_value=service):
            response = self.post_try_on()

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["detail"],
            {"message": "Clothsy request failed.", "code": "RATE_LIMITED"},
        )
        self.assertNotIn(sensitive_marker, response.text)

    def test_invalid_result_url_uses_safe_structured_error(self) -> None:
        sensitive_marker = "private provider detail"
        service = FailingClothsyService(ClothsyError(sensitive_marker, code="INVALID_TRYON_RESPONSE"))

        with patch("backend.main.ClothsyService", return_value=service):
            response = self.post_try_on()

        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["detail"],
            {"message": "Clothsy returned an invalid try-on response.", "code": "INVALID_TRYON_RESPONSE"},
        )
        self.assertNotIn(sensitive_marker, response.text)

    def test_try_on_timeout_uses_safe_structured_error(self) -> None:
        sensitive_marker = "private provider timeout detail"
        service = FailingClothsyService(
            ClothsyError(sensitive_marker, status_code=504, code="TRYON_TIMEOUT")
        )

        with patch("backend.main.ClothsyService", return_value=service):
            response = self.post_try_on()

        self.assertEqual(response.status_code, 504)
        self.assertEqual(
            response.json()["detail"],
            {"message": "The try-on request exceeded its time limit.", "code": "TRYON_TIMEOUT"},
        )
        self.assertNotIn(sensitive_marker, response.text)

    def test_missing_key_response_preserves_safe_configuration_code(self) -> None:
        service = FailingClothsyService(ClothsyNotConfiguredError())

        with patch("backend.main.ClothsyService", return_value=service):
            response = self.post_try_on()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["code"], "CLOTHSY_NOT_CONFIGURED")
        self.assertNotIn("test-key", response.text)

    def test_same_origin_browser_request_uses_server_side_token(self) -> None:
        browser_client = TestClient(
            app,
            base_url="https://vestra.example",
            client=("203.0.113.10", 50000),
        )
        service = FailingClothsyService(ClothsyNotConfiguredError())
        try:
            with patch.dict("os.environ", {"VESTRA_TRYON_TOKEN": "unit-test-token"}):
                with patch("backend.main.ClothsyService", return_value=service):
                    response = self.post_try_on(
                        browser_client,
                        {"Origin": "https://vestra.example"},
                    )
        finally:
            browser_client.close()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["code"], "CLOTHSY_NOT_CONFIGURED")
        self.assertNotIn("unit-test-token", response.text)

    def test_render_public_url_is_used_when_proxy_terminates_tls(self) -> None:
        proxy_client = TestClient(
            app,
            base_url="http://vestra.internal",
            client=("203.0.113.10", 50000),
        )
        service = FailingClothsyService(ClothsyNotConfiguredError())
        environment = {
            "VESTRA_TRYON_TOKEN": "unit-test-token",
            "RENDER_EXTERNAL_URL": "https://vestra.example",
        }
        try:
            with patch.dict("os.environ", environment):
                with patch("backend.main.ClothsyService", return_value=service):
                    response = self.post_try_on(
                        proxy_client,
                        {"Origin": "https://vestra.example"},
                    )
        finally:
            proxy_client.close()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["code"], "CLOTHSY_NOT_CONFIGURED")

    def test_explicit_public_origin_overrides_render_default(self) -> None:
        proxy_client = TestClient(
            app,
            base_url="http://vestra.internal",
            client=("203.0.113.10", 50000),
        )
        service = FailingClothsyService(ClothsyNotConfiguredError())
        environment = {
            "VESTRA_TRYON_TOKEN": "unit-test-token",
            "RENDER_EXTERNAL_URL": "https://vestra.example",
            "VESTRA_PUBLIC_ORIGIN": "https://custom.vestra.example",
        }
        try:
            with patch.dict("os.environ", environment):
                with patch("backend.main.ClothsyService", return_value=service):
                    response = self.post_try_on(
                        proxy_client,
                        {"Origin": "https://custom.vestra.example"},
                    )
        finally:
            proxy_client.close()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["code"], "CLOTHSY_NOT_CONFIGURED")

    def test_cross_origin_browser_request_still_requires_bearer_token(self) -> None:
        browser_client = TestClient(
            app,
            base_url="https://vestra.example",
            client=("203.0.113.10", 50000),
        )
        try:
            with patch.dict("os.environ", {"VESTRA_TRYON_TOKEN": "unit-test-token"}):
                response = self.post_try_on(
                    browser_client,
                    {"Origin": "https://attacker.example"},
                )
        finally:
            browser_client.close()

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"]["code"], "TRYON_UNAUTHORIZED")

    def test_remote_try_on_requires_a_configured_bearer_token(self) -> None:
        remote_client = TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            client=("203.0.113.10", 50000),
        )
        try:
            response = self.post_try_on(remote_client)
        finally:
            remote_client.close()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["code"], "TRYON_AUTH_NOT_CONFIGURED")

    def test_remote_try_on_rejects_missing_or_invalid_bearer_token(self) -> None:
        remote_client = TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            client=("203.0.113.10", 50000),
        )
        try:
            with patch.dict("os.environ", {"VESTRA_TRYON_TOKEN": "unit-test-token"}):
                response = self.post_try_on(remote_client, {"Authorization": "Bearer invalid-token"})
        finally:
            remote_client.close()

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"]["code"], "TRYON_UNAUTHORIZED")
        self.assertNotIn("unit-test-token", response.text)

    def test_remote_try_on_accepts_a_valid_bearer_token_without_provider_call(self) -> None:
        remote_client = TestClient(
            app,
            base_url="http://127.0.0.1:8000",
            client=("203.0.113.10", 50000),
        )
        service = FailingClothsyService(ClothsyNotConfiguredError())
        try:
            with patch.dict("os.environ", {"VESTRA_TRYON_TOKEN": "unit-test-token"}):
                with patch("backend.main.ClothsyService", return_value=service):
                    response = self.post_try_on(remote_client, {"Authorization": "Bearer unit-test-token"})
        finally:
            remote_client.close()

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["code"], "CLOTHSY_NOT_CONFIGURED")
        self.assertNotIn("unit-test-token", response.text)

    def test_try_on_rate_limit_stops_requests_before_provider_use(self) -> None:
        service = FailingClothsyService(ClothsyNotConfiguredError())
        with patch("backend.main.ClothsyService", return_value=service) as service_factory:
            responses = [self.post_try_on() for _ in range(6)]

        self.assertEqual([response.status_code for response in responses[:5]], [503] * 5)
        self.assertEqual(responses[5].status_code, 429)
        self.assertEqual(responses[5].json()["detail"]["code"], "TRYON_RATE_LIMITED")
        self.assertGreater(int(responses[5].headers["Retry-After"]), 0)
        self.assertEqual(service_factory.call_count, 5)


if __name__ == "__main__":
    unittest.main()
