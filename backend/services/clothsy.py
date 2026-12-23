"""Server-side Clothsy AI HTTP integration.

The implementation follows Clothsy's documented HTTP API rather than the
JavaScript SDK so the existing FastAPI backend can keep the credential private.
No request is made until a non-empty CLOTHSY_API_KEY is available.
"""

from __future__ import annotations

import asyncio
import math
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
from dotenv import load_dotenv


ROOT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
load_dotenv(dotenv_path=ROOT_ENV_FILE)

BASE_URL = "https://api.clothsyai.fabricvton.com/api/v1"
MAX_IMAGE_BYTES = 4 * 1024 * 1024
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png"}
TRANSIENT_STATUS_CODES = {429, 500, 502, 503}
SAFE_PROVIDER_ERROR_CODES = {"INTERNAL_ERROR", "RATE_LIMITED", "UNAVAILABLE"}
DEFAULT_MAX_RETRIES = 3
DEFAULT_BACKOFF_BASE_SECONDS = 1.0
DEFAULT_MAX_BACKOFF_SECONDS = 8.0


class ClothsyError(RuntimeError):
    """A documented or safely mapped Clothsy failure."""

    def __init__(self, message: str, *, status_code: int = 502, code: str = "CLOTHSY_ERROR", retry_after: str | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.retry_after = retry_after


class ClothsyNotConfiguredError(ClothsyError):
    """Raised before any provider request when the server key is absent."""

    def __init__(self) -> None:
        super().__init__("Clothsy integration is not configured. Add CLOTHSY_API_KEY to the server environment.", status_code=503, code="CLOTHSY_NOT_CONFIGURED")


@dataclass(frozen=True)
class UploadedImage:
    id: str
    expires_at: str | None


@dataclass(frozen=True)
class TryOnResult:
    id: str
    result_url: str


SleepFunction = Callable[[float], Awaitable[Any]]


class ClothsyService:
    """Small, injectable client for Clothsy's documented REST endpoints."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
        base_url: str = BASE_URL,
        poll_interval_seconds: float = 2.5,
        max_poll_attempts: int = 72,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base_seconds: float = DEFAULT_BACKOFF_BASE_SECONDS,
        max_backoff_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS,
        overall_timeout_seconds: float = 240.0,
        sleep: SleepFunction = asyncio.sleep,
    ) -> None:
        if not math.isfinite(overall_timeout_seconds) or overall_timeout_seconds <= 0:
            raise ValueError("overall_timeout_seconds must be a positive finite number")
        self.api_key = api_key if api_key is not None else os.getenv("CLOTHSY_API_KEY")
        self.base_url = base_url.rstrip("/")
        self._client = client
        self._owns_client = client is None
        self.poll_interval_seconds = poll_interval_seconds
        self.max_poll_attempts = max_poll_attempts
        self.max_retries = max(0, max_retries)
        self.backoff_base_seconds = max(0.0, backoff_base_seconds)
        self.max_backoff_seconds = max(self.backoff_base_seconds, max_backoff_seconds)
        self.overall_timeout_seconds = overall_timeout_seconds
        self._sleep = sleep

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    async def __aenter__(self) -> "ClothsyService":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    def _require_configured(self) -> None:
        if not self.is_configured:
            raise ClothsyNotConfiguredError()

    def _headers(self, *, idempotency_key: str | None = None) -> dict[str, str]:
        self._require_configured()
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(75.0, connect=10.0))
        return self._client

    def _retry_delay(self, response: httpx.Response | None, retry_number: int) -> float:
        """Return a bounded Retry-After delay or exponential backoff."""

        if response is not None:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    return min(max(0.0, float(retry_after)), self.max_backoff_seconds)
                except ValueError:
                    pass
        return min(self.backoff_base_seconds * (2**retry_number), self.max_backoff_seconds)

    async def _request_with_retries(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        retryable: bool,
        retry_timeouts: bool = True,
        **kwargs: Any,
    ) -> httpx.Response:
        """Retry only documented transient failures for safe/replayable requests."""

        client = await self._get_client()
        retry_number = 0
        while True:
            try:
                response = await client.request(method, url, headers=headers, **kwargs)
            except httpx.TimeoutException as error:
                if not retryable or not retry_timeouts or retry_number >= self.max_retries:
                    raise ClothsyError(
                        "Clothsy request timed out.",
                        status_code=504,
                        code="CLOTHSY_TIMEOUT",
                    ) from error
                await self._sleep(self._retry_delay(None, retry_number))
                retry_number += 1
                continue
            except httpx.HTTPError as error:
                raise ClothsyError(
                    "Clothsy request failed.",
                    code="CLOTHSY_REQUEST_FAILED",
                ) from error

            if response.status_code not in TRANSIENT_STATUS_CODES or not retryable:
                return response
            if retry_number >= self.max_retries:
                return response
            await self._sleep(self._retry_delay(response, retry_number))
            retry_number += 1

    async def _response_error(self, response: httpx.Response) -> None:
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        provider_code = payload.get("code")
        code = provider_code if isinstance(provider_code, str) and provider_code in SAFE_PROVIDER_ERROR_CODES else "CLOTHSY_HTTP_ERROR"
        retry_after = response.headers.get("Retry-After")
        try:
            retry_delay = float(retry_after) if retry_after is not None else None
        except ValueError:
            retry_delay = None
        if retry_delay is None or not math.isfinite(retry_delay):
            retry_after = None
        else:
            retry_after = str(min(max(0.0, retry_delay), self.max_backoff_seconds))
        raise ClothsyError(
            "Clothsy request failed.",
            status_code=response.status_code,
            code=code,
            retry_after=retry_after,
        )

    async def upload_image(self, image: bytes, *, filename: str, content_type: str) -> UploadedImage:
        """Upload one validated JPEG/PNG to POST /images."""

        self._require_configured()
        if content_type not in ALLOWED_IMAGE_TYPES:
            raise ClothsyError("Clothsy accepts JPEG or PNG images only.", status_code=422, code="UNSUPPORTED_IMAGE")
        if not image or len(image) > MAX_IMAGE_BYTES:
            raise ClothsyError("Each image must be 4 MB or smaller.", status_code=413, code="IMAGE_TOO_LARGE")

        client = await self._get_client()
        try:
            response = await client.post(
                f"{self.base_url}/images",
                headers=self._headers(),
                files={"file": (filename or "image", image, content_type)},
            )
        except httpx.TimeoutException as error:
            raise ClothsyError("Clothsy image upload timed out.", status_code=504, code="CLOTHSY_TIMEOUT") from error
        except httpx.HTTPError as error:
            raise ClothsyError("Clothsy image upload failed.", code="CLOTHSY_REQUEST_FAILED") from error
        if response.status_code != 201:
            await self._response_error(response)
        payload = response.json()
        image_id = payload.get("id")
        if not isinstance(image_id, str) or not image_id.startswith("img_"):
            raise ClothsyError("Clothsy returned an invalid uploaded image id.", code="INVALID_IMAGE_RESPONSE")
        return UploadedImage(id=image_id, expires_at=payload.get("expiresAt"))

    async def create_try_on(
        self,
        *,
        person_image: bytes,
        person_filename: str,
        person_content_type: str,
        garment_image: bytes,
        garment_filename: str,
        garment_content_type: str,
        consent: bool,
        title: str | None = None,
    ) -> TryOnResult:
        """Bound the complete upload, creation, and polling workflow by one deadline."""

        self._require_configured()
        if consent is not True:
            raise ClothsyError("Explicit adult consent is required before processing a photograph.", status_code=422, code="CONSENT_REQUIRED")

        try:
            return await asyncio.wait_for(
                self._create_try_on(
                    person_image=person_image,
                    person_filename=person_filename,
                    person_content_type=person_content_type,
                    garment_image=garment_image,
                    garment_filename=garment_filename,
                    garment_content_type=garment_content_type,
                    title=title,
                ),
                timeout=self.overall_timeout_seconds,
            )
        except asyncio.TimeoutError as error:
            raise ClothsyError(
                "Clothsy try-on exceeded the overall request deadline.",
                status_code=504,
                code="TRYON_TIMEOUT",
            ) from error

    async def _create_try_on(
        self,
        *,
        person_image: bytes,
        person_filename: str,
        person_content_type: str,
        garment_image: bytes,
        garment_filename: str,
        garment_content_type: str,
        title: str | None,
    ) -> TryOnResult:
        person = await self.upload_image(person_image, filename=person_filename, content_type=person_content_type)
        garment = await self.upload_image(garment_image, filename=garment_filename, content_type=garment_content_type)
        request_body: dict[str, Any] = {
            "personImageId": person.id,
            "garmentImageId": garment.id,
            "consent": True,
        }
        if title:
            request_body["title"] = Path(title).stem[:120]

        idempotency_key = str(uuid.uuid4())
        response = await self._request_with_retries(
            "POST",
            f"{self.base_url}/tryons",
            headers={**self._headers(idempotency_key=idempotency_key), "Content-Type": "application/json"},
            retryable=True,
            retry_timeouts=False,
            json=request_body,
        )
        if response.status_code != 202:
            await self._response_error(response)
        payload = response.json()
        tryon_id = payload.get("id")
        if not isinstance(tryon_id, str) or not tryon_id:
            raise ClothsyError("Clothsy returned an invalid try-on id.", code="INVALID_TRYON_RESPONSE")
        return await self.wait_for_result(tryon_id)

    async def wait_for_result(self, tryon_id: str) -> TryOnResult:
        """Poll GET /tryons/{id} every 2–3 seconds as documented."""

        self._require_configured()
        for attempt in range(self.max_poll_attempts):
            response = await self._request_with_retries(
                "GET",
                f"{self.base_url}/tryons/{tryon_id}",
                headers=self._headers(),
                retryable=True,
            )
            if response.status_code != 200:
                await self._response_error(response)
            payload = response.json()
            if not isinstance(payload, dict):
                raise ClothsyError("Clothsy returned an invalid try-on result.", code="INVALID_TRYON_RESPONSE")
            status = payload.get("status")
            if status == "success":
                result_url = payload.get("resultUrl")
                if not isinstance(result_url, str) or not result_url.strip():
                    raise ClothsyError("Clothsy returned an invalid try-on result.", code="INVALID_TRYON_RESPONSE")
                try:
                    parsed_result_url = httpx.URL(result_url.strip())
                except httpx.InvalidURL as error:
                    raise ClothsyError("Clothsy returned an invalid try-on result.", code="INVALID_TRYON_RESPONSE") from error
                if parsed_result_url.scheme not in {"http", "https"} or not parsed_result_url.host:
                    raise ClothsyError("Clothsy returned an invalid try-on result.", code="INVALID_TRYON_RESPONSE")
                return TryOnResult(id=tryon_id, result_url=str(parsed_result_url))
            if status == "failed":
                raise ClothsyError(
                    "Clothsy could not complete the try-on.",
                    status_code=502,
                    code="TRYON_FAILED",
                )
            if status != "pending":
                raise ClothsyError("Clothsy returned an unknown try-on status.", code="INVALID_TRYON_STATUS")
            if attempt < self.max_poll_attempts - 1:
                await self._sleep(self.poll_interval_seconds)
        raise ClothsyError("Clothsy did not finish the try-on within the allowed wait time.", status_code=504, code="TRYON_TIMEOUT")
