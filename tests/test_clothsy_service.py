import asyncio
import json
import unittest

import httpx

from backend.services.clothsy import ClothsyError, ClothsyNotConfiguredError, ClothsyService


class ClothsyServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_key_stops_before_network_request(self) -> None:
        calls = []

        async def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(500, request=request)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        service = ClothsyService(api_key="", client=client)
        with self.assertRaises(ClothsyNotConfiguredError):
            await service.upload_image(b"image", filename="person.jpg", content_type="image/jpeg")
        self.assertEqual(calls, [])
        await client.aclose()

    async def test_provider_error_body_is_sanitized_and_known_code_is_preserved(self) -> None:
        response = httpx.Response(
            429,
            headers={"Retry-After": "4"},
            json={"error": "private provider detail", "code": "RATE_LIMITED"},
            request=httpx.Request("GET", "https://mock.clothsy.test"),
        )
        service = ClothsyService(api_key="test-key")

        with self.assertRaises(ClothsyError) as context:
            await service._response_error(response)

        self.assertEqual(context.exception.message, "Clothsy request failed.")
        self.assertEqual(context.exception.code, "RATE_LIMITED")
        self.assertEqual(context.exception.retry_after, "4.0")
        self.assertNotIn("private provider detail", str(context.exception))

    async def test_untrusted_provider_code_and_retry_after_are_not_forwarded(self) -> None:
        sensitive_marker = "private-provider-token-data"
        response = httpx.Response(
            502,
            headers={"Retry-After": sensitive_marker},
            json={"error": sensitive_marker, "code": sensitive_marker},
            request=httpx.Request("GET", "https://mock.clothsy.test"),
        )
        service = ClothsyService(api_key="test-key")

        with self.assertRaises(ClothsyError) as context:
            await service._response_error(response)

        self.assertEqual(context.exception.message, "Clothsy request failed.")
        self.assertEqual(context.exception.code, "CLOTHSY_HTTP_ERROR")
        self.assertIsNone(context.exception.retry_after)
        self.assertNotIn(sensitive_marker, str(context.exception))

    async def test_failed_try_on_message_is_sanitized(self) -> None:
        sensitive_marker = "private-provider-token-data"

        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"status": "failed", "message": sensitive_marker}, request=request)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        service = ClothsyService(api_key="test-key", client=client)

        with self.assertRaises(ClothsyError) as context:
            await service.wait_for_result("tryon-1")

        self.assertEqual(context.exception.message, "Clothsy could not complete the try-on.")
        self.assertEqual(context.exception.code, "TRYON_FAILED")
        self.assertNotIn(sensitive_marker, str(context.exception))
        await client.aclose()

    async def test_success_with_missing_or_invalid_result_url_is_rejected(self) -> None:
        invalid_payloads = [
            {"status": "success"},
            {"status": "success", "resultUrl": None},
            {"status": "success", "resultUrl": ""},
            {"status": "success", "resultUrl": "   "},
            {"status": "success", "resultUrl": "not a URL"},
            {"status": "success", "resultUrl": "ftp://example.test/result.png"},
            {"status": "success", "resultUrl": "https://"},
            {"status": "success", "resultUrl": "https://[::1"},
            [],
        ]

        for payload in invalid_payloads:
            async def handler(request: httpx.Request, response_payload=payload) -> httpx.Response:
                return httpx.Response(200, json=response_payload, request=request)

            client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            service = ClothsyService(api_key="test-key", client=client)
            with self.subTest(payload=payload):
                with self.assertRaises(ClothsyError) as context:
                    await service.wait_for_result("tryon-1")
                self.assertEqual(context.exception.status_code, 502)
                self.assertEqual(context.exception.code, "INVALID_TRYON_RESPONSE")
                self.assertEqual(context.exception.message, "Clothsy returned an invalid try-on result.")
            await client.aclose()

    async def test_transport_exception_messages_are_sanitized(self) -> None:
        sensitive_marker = "private-provider-token-data"

        async def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError(sensitive_marker, request=request)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        service = ClothsyService(api_key="test-key", client=client, max_retries=0)

        with self.assertRaises(ClothsyError) as upload_error:
            await service.upload_image(b"image", filename="person.jpg", content_type="image/jpeg")
        self.assertEqual(upload_error.exception.message, "Clothsy image upload failed.")
        self.assertNotIn(sensitive_marker, str(upload_error.exception))

        with self.assertRaises(ClothsyError) as request_error:
            await service._request_with_retries(
                "GET",
                "https://mock.clothsy.test/api/v1/tryons/tryon-1",
                headers={"Authorization": "Bearer test-key"},
                retryable=True,
            )
        self.assertEqual(request_error.exception.message, "Clothsy request failed.")
        self.assertNotIn(sensitive_marker, str(request_error.exception))
        await client.aclose()

    async def test_upload_create_and_poll_follow_documented_contract(self) -> None:
        calls: list[httpx.Request] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            if request.url.path.endswith("/images"):
                self.assertEqual(request.method, "POST")
                self.assertIn(b'name="file"', request.content)
                image_id = "img_person" if len([call for call in calls if call.url.path.endswith("/images")]) == 1 else "img_garment"
                return httpx.Response(201, json={"id": image_id, "expiresAt": "2099-01-01T00:00:00Z"}, request=request)
            if request.method == "POST" and request.url.path.endswith("/tryons"):
                body = json.loads(request.content)
                self.assertEqual(body, {"personImageId": "img_person", "garmentImageId": "img_garment", "title": "Denim Jacket", "consent": True})
                self.assertTrue(request.headers.get("Idempotency-Key"))
                return httpx.Response(202, json={"id": "tryon-1", "status": "pending"}, request=request)
            self.assertEqual(request.method, "GET")
            return httpx.Response(200, json={"id": "tryon-1", "status": "success", "resultUrl": "https://api.clothsyai.fabricvton.com/i/result"}, request=request)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        service = ClothsyService(
            api_key="test-key",
            client=client,
            base_url="https://mock.clothsy.test/api/v1",
            poll_interval_seconds=0,
            max_poll_attempts=2,
        )
        result = await service.create_try_on(
            person_image=b"person",
            person_filename="person.jpg",
            person_content_type="image/jpeg",
            garment_image=b"garment",
            garment_filename="garment.png",
            garment_content_type="image/png",
            consent=True,
            title="Denim Jacket",
        )
        self.assertEqual(result.result_url, "https://api.clothsyai.fabricvton.com/i/result")
        self.assertEqual([call.url.path for call in calls], ["/api/v1/images", "/api/v1/images", "/api/v1/tryons", "/api/v1/tryons/tryon-1"])
        self.assertTrue(all(call.headers.get("Authorization") == "Bearer test-key" for call in calls))
        await client.aclose()

    async def test_transient_creation_failure_retries_with_same_idempotency_key(self) -> None:
        calls: list[httpx.Request] = []
        sleeps: list[float] = []
        creation_attempts = 0

        async def handler(request: httpx.Request) -> httpx.Response:
            nonlocal creation_attempts
            calls.append(request)
            if request.url.path.endswith("/images"):
                image_id = "img_person" if len([call for call in calls if call.url.path.endswith("/images")]) == 1 else "img_garment"
                return httpx.Response(201, json={"id": image_id}, request=request)
            if request.method == "POST":
                creation_attempts += 1
                if creation_attempts == 1:
                    return httpx.Response(503, json={"error": "temporarily unavailable", "code": "UNAVAILABLE"}, request=request)
                return httpx.Response(202, json={"id": "tryon-1", "status": "pending"}, request=request)
            return httpx.Response(200, json={"status": "success", "resultUrl": "https://example.test/result.jpg"}, request=request)

        async def record_sleep(delay: float) -> None:
            sleeps.append(delay)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        service = ClothsyService(api_key="test-key", client=client, poll_interval_seconds=0, sleep=record_sleep)
        result = await service.create_try_on(
            person_image=b"person", person_filename="person.jpg", person_content_type="image/jpeg",
            garment_image=b"garment", garment_filename="garment.jpg", garment_content_type="image/jpeg",
            consent=True,
        )

        create_requests = [request for request in calls if request.url.path.endswith("/tryons") and request.method == "POST"]
        self.assertEqual(result.result_url, "https://example.test/result.jpg")
        self.assertEqual(creation_attempts, 2)
        self.assertEqual(create_requests[0].headers["Idempotency-Key"], create_requests[1].headers["Idempotency-Key"])
        self.assertEqual(sleeps, [1.0])
        await client.aclose()

    async def test_retry_limit_is_bounded(self) -> None:
        sleeps: list[float] = []
        creation_attempts = 0

        async def handler(request: httpx.Request) -> httpx.Response:
            nonlocal creation_attempts
            if request.url.path.endswith("/images"):
                return httpx.Response(201, json={"id": "img_test"}, request=request)
            creation_attempts += 1
            return httpx.Response(500, json={"error": "server error", "code": "INTERNAL_ERROR"}, request=request)

        async def record_sleep(delay: float) -> None:
            sleeps.append(delay)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        service = ClothsyService(api_key="test-key", client=client, max_retries=2, sleep=record_sleep)
        with self.assertRaises(ClothsyError) as context:
            await service.create_try_on(
                person_image=b"person", person_filename="person.jpg", person_content_type="image/jpeg",
                garment_image=b"garment", garment_filename="garment.jpg", garment_content_type="image/jpeg",
                consent=True,
            )
        self.assertEqual(context.exception.status_code, 500)
        self.assertEqual(creation_attempts, 3)
        self.assertEqual(sleeps, [1.0, 2.0])
        await client.aclose()

    async def test_retry_after_header_is_respected_and_bounded(self) -> None:
        sleeps: list[float] = []
        creation_attempts = 0

        async def handler(request: httpx.Request) -> httpx.Response:
            nonlocal creation_attempts
            if request.url.path.endswith("/images"):
                return httpx.Response(201, json={"id": "img_test"}, request=request)
            if request.method == "POST":
                creation_attempts += 1
                if creation_attempts == 1:
                    return httpx.Response(429, headers={"Retry-After": "4"}, json={"error": "slow down", "code": "RATE_LIMITED"}, request=request)
                return httpx.Response(202, json={"id": "tryon-1", "status": "pending"}, request=request)
            return httpx.Response(200, json={"status": "success", "resultUrl": "https://example.test/result.jpg"}, request=request)

        async def record_sleep(delay: float) -> None:
            sleeps.append(delay)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        service = ClothsyService(api_key="test-key", client=client, poll_interval_seconds=0, sleep=record_sleep)
        await service.create_try_on(
            person_image=b"person", person_filename="person.jpg", person_content_type="image/jpeg",
            garment_image=b"garment", garment_filename="garment.jpg", garment_content_type="image/jpeg",
            consent=True,
        )
        self.assertEqual(sleeps, [4.0])
        await client.aclose()

    async def test_network_timeout_does_not_retry_try_on_creation(self) -> None:
        sleeps: list[float] = []
        creation_attempts = 0

        async def handler(request: httpx.Request) -> httpx.Response:
            nonlocal creation_attempts
            if request.url.path.endswith("/images"):
                return httpx.Response(201, json={"id": "img_test"}, request=request)
            if request.method == "POST":
                creation_attempts += 1
                raise httpx.ReadTimeout("simulated timeout", request=request)
            return httpx.Response(200, json={"status": "success", "resultUrl": "https://example.test/result.jpg"}, request=request)

        async def record_sleep(delay: float) -> None:
            sleeps.append(delay)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        service = ClothsyService(api_key="test-key", client=client, poll_interval_seconds=0, sleep=record_sleep)
        with self.assertRaises(ClothsyError) as context:
            await service.create_try_on(
                person_image=b"person", person_filename="person.jpg", person_content_type="image/jpeg",
                garment_image=b"garment", garment_filename="garment.jpg", garment_content_type="image/jpeg",
                consent=True,
            )
        self.assertEqual(context.exception.code, "CLOTHSY_TIMEOUT")
        self.assertEqual(context.exception.message, "Clothsy request timed out.")
        self.assertEqual(creation_attempts, 1)
        self.assertEqual(sleeps, [])
        await client.aclose()

    async def test_overall_deadline_covers_upload_and_returns_safe_timeout(self) -> None:
        calls: list[httpx.Request] = []

        async def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            await asyncio.sleep(0.1)
            return httpx.Response(201, json={"id": "img_test"}, request=request)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        service = ClothsyService(api_key="test-key", client=client, overall_timeout_seconds=0.01)
        with self.assertRaises(ClothsyError) as context:
            await service.create_try_on(
                person_image=b"person", person_filename="person.jpg", person_content_type="image/jpeg",
                garment_image=b"garment", garment_filename="garment.jpg", garment_content_type="image/jpeg",
                consent=True,
            )

        self.assertEqual(context.exception.status_code, 504)
        self.assertEqual(context.exception.code, "TRYON_TIMEOUT")
        self.assertEqual(context.exception.message, "Clothsy try-on exceeded the overall request deadline.")
        self.assertEqual(len(calls), 1)
        await client.aclose()


if __name__ == "__main__":
    unittest.main()
