"""FastAPI application for VESTRA AI."""

from contextlib import asynccontextmanager
from collections import deque
import ipaddress
import os
from pathlib import Path
import re
import secrets
import time

import httpx
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from .services.clothsy import ClothsyError, ClothsyNotConfiguredError, ClothsyService
from .database import (
    create_favorite_outfit,
    create_outfit,
    create_wardrobe_item,
    delete_outfit,
    delete_wardrobe_item,
    initialize_database,
    ensure_starter_kit,
    list_favorite_outfits,
    list_outfits,
    list_wardrobe_items,
    get_outfit,
    update_outfit,
    update_wardrobe_item,
)
from .stylist_engine import category_key, generate_recommendations
from .auth import require_user


SOURCE_FRONTEND_PATH = Path(__file__).resolve().parent.parent / "frontend"
BUILD_FRONTEND_PATH = SOURCE_FRONTEND_PATH / "dist"
FRONTEND_PATH = (
    BUILD_FRONTEND_PATH if BUILD_FRONTEND_PATH.is_dir() else SOURCE_FRONTEND_PATH
)
MAX_IMAGE_BYTES = 4 * 1024 * 1024
ALLOWED_IMAGE_TYPES = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
}
TRYON_RATE_LIMIT = 5
TRYON_RATE_WINDOW_SECONDS = 600
_tryon_attempts: dict[str, deque[float]] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield


app = FastAPI(title="VESTRA AI API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:8001", "http://localhost:8001"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


class WardrobeItemFields(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    category: str = Field(min_length=1, max_length=50)
    color: str = Field(min_length=1, max_length=50)
    image_url: str | None = Field(default=None, max_length=500)


class WardrobeItemCreate(WardrobeItemFields):
    pass


class WardrobeItemUpdate(WardrobeItemFields):
    pass


class StylistPreferences(BaseModel):
    occasion: Literal["everyday", "work", "evening", "weekend", "travel"]
    style_preference: Literal["minimal", "classic", "relaxed", "statement", "romantic"]
    colour_preference: Literal["any", "neutral", "monochrome", "warm", "cool", "contrast"]


class FavoriteOutfitCreate(StylistPreferences):
    item_ids: list[int] = Field(min_length=1, max_length=6)


class OutfitCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    top_id: int | None = Field(default=None, gt=0)
    bottom_id: int | None = Field(default=None, gt=0)
    dress_id: int | None = Field(default=None, gt=0)
    outerwear_id: int | None = Field(default=None, gt=0)
    footwear_id: int | None = Field(default=None, gt=0)
    accessory_id: int | None = Field(default=None, gt=0)


class OutfitUpdate(OutfitCreate):
    pass


OUTFIT_SLOT_FIELDS = {
    "top": "top_id",
    "bottom": "bottom_id",
    "dress": "dress_id",
    "outerwear": "outerwear_id",
    "footwear": "footwear_id",
    "accessory": "accessory_id",
}

SAFE_CLOTHSY_ERROR_MESSAGES = {
    "CLOTHSY_NOT_CONFIGURED": "Clothsy integration is not configured. Add CLOTHSY_API_KEY to the server environment.",
    "CLOTHSY_TIMEOUT": "Clothsy request timed out.",
    "CLOTHSY_REQUEST_FAILED": "Clothsy request failed.",
    "CLOTHSY_HTTP_ERROR": "Clothsy request failed.",
    "UNSUPPORTED_IMAGE": "Clothsy accepts JPEG or PNG images only.",
    "IMAGE_TOO_LARGE": "Each image must be 4 MB or smaller.",
    "CONSENT_REQUIRED": "Explicit adult consent is required before processing a photograph.",
    "INVALID_IMAGE_RESPONSE": "Clothsy returned an invalid image response.",
    "INVALID_TRYON_RESPONSE": "Clothsy returned an invalid try-on response.",
    "TRYON_FAILED": "Clothsy could not complete the try-on.",
    "INVALID_TRYON_STATUS": "Clothsy returned an invalid try-on status.",
    "TRYON_TIMEOUT": "The try-on request exceeded its time limit.",
    "INTERNAL_ERROR": "Clothsy request failed.",
    "RATE_LIMITED": "Clothsy request failed.",
    "UNAVAILABLE": "Clothsy request failed.",
}
SAFE_CLOTHSY_ERROR_CODES = set(SAFE_CLOTHSY_ERROR_MESSAGES) | {"CLOTHSY_ERROR"}


def outfit_slots(payload: OutfitCreate) -> dict[str, int]:
    return {
        slot: getattr(payload, field)
        for slot, field in OUTFIT_SLOT_FIELDS.items()
        if getattr(payload, field) is not None
    }


def validate_outfit_slots(slots: dict[str, int], owner_id: str) -> None:
    has_dress = "dress" in slots
    has_top = "top" in slots
    has_bottom = "bottom" in slots
    if has_dress and (has_top or has_bottom):
        raise HTTPException(status_code=422, detail="Choose a dress or a top-and-bottom combination.")
    if not has_dress and not (has_top and has_bottom):
        raise HTTPException(status_code=422, detail="Choose a dress or both a top and a bottom.")
    if len(set(slots.values())) != len(slots):
        raise HTTPException(status_code=422, detail="Select each garment only once.")
    items = {item["id"]: item for item in list_wardrobe_items(owner_id=owner_id) if item["id"] in slots.values()}
    missing_ids = sorted(set(slots.values()) - set(items))
    if missing_ids:
        raise HTTPException(status_code=404, detail=f"Wardrobe item {missing_ids[0]} no longer exists.")
    for slot, item_id in slots.items():
        if category_key(str(items[item_id]["category"])) != slot:
            raise HTTPException(status_code=422, detail=f"The selected garment is not a valid {slot}.")


def _is_local_demo_request(request: Request) -> bool:
    client = request.client
    if client is None:
        return False
    try:
        client_ip = ipaddress.ip_address(client.host)
    except ValueError:
        return False
    hostname = (request.url.hostname or "").strip("[]").lower()
    try:
        host_is_local = hostname == "localhost" or ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        host_is_local = hostname == "localhost"
    forwarded = any(
        request.headers.get(header)
        for header in ("forwarded", "x-forwarded-for", "x-forwarded-host")
    )
    return client_ip.is_loopback and host_is_local and not forwarded


def _is_same_origin_request(request: Request) -> bool:
    """Accept browser requests served by this exact origin.

    This is a same-origin/CSRF boundary for the public demo, not user
    authentication. The provider credential remains server-side.
    """

    origin = request.headers.get("Origin", "")
    configured_origin = (
        os.getenv("VESTRA_PUBLIC_ORIGIN", "").strip()
        or os.getenv("RENDER_EXTERNAL_URL", "").strip()
    )
    if not configured_origin:
        render_hostname = os.getenv("RENDER_EXTERNAL_HOSTNAME", "").strip()
        if render_hostname:
            configured_origin = f"https://{render_hostname}"
    if not configured_origin:
        # Local/dev fallback. Render's proxy terminates TLS before forwarding
        # HTTP to Uvicorn, so request.base_url is not a reliable public origin.
        configured_origin = str(request.base_url)

    try:
        parsed_origin = urlsplit(origin)
        expected_origin = urlsplit(configured_origin)
        return (
            parsed_origin.scheme in {"http", "https"}
            and bool(parsed_origin.netloc)
            and not parsed_origin.username
            and not parsed_origin.password
            and parsed_origin.path in {"", "/"}
            and not parsed_origin.query
            and not parsed_origin.fragment
            and expected_origin.scheme in {"http", "https"}
            and bool(expected_origin.netloc)
            and not expected_origin.username
            and not expected_origin.password
            and expected_origin.path in {"", "/"}
            and not expected_origin.query
            and not expected_origin.fragment
            and parsed_origin.scheme.lower() == expected_origin.scheme.lower()
            and parsed_origin.netloc.lower() == expected_origin.netloc.lower()
        )
    except ValueError:
        return False


def _authorize_try_on_request(request: Request) -> None:
    # When Neon Auth is configured, its signed user JWT is the required access
    # credential (verified by require_user immediately after this check).
    if os.getenv("NEON_AUTH_BASE_URL", "").strip():
        return
    configured_token = os.getenv("VESTRA_TRYON_TOKEN", "").strip()
    if not configured_token and _is_local_demo_request(request):
        return
    # The deployed frontend and API share one origin. A browser automatically
    # supplies Origin on this multipart POST, so the server can validate the
    # request without exposing its static bearer secret to frontend JavaScript.
    if configured_token and _is_same_origin_request(request):
        return
    if not configured_token:
        raise HTTPException(
            status_code=503,
            detail={
                "message": "Remote try-on access is disabled until the server token is configured.",
                "code": "TRYON_AUTH_NOT_CONFIGURED",
            },
        )
    authorization = request.headers.get("Authorization", "")
    scheme, separator, supplied_token = authorization.partition(" ")
    if (
        not separator
        or scheme.lower() != "bearer"
        or not secrets.compare_digest(supplied_token, configured_token)
    ):
        raise HTTPException(
            status_code=401,
            detail={"message": "A valid Bearer token is required for try-on requests.", "code": "TRYON_UNAUTHORIZED"},
            headers={"WWW-Authenticate": "Bearer"},
        )


def _enforce_try_on_rate_limit(request: Request) -> None:
    client = request.client
    client_key = client.host if client else "unknown"
    now = time.monotonic()
    cutoff = now - TRYON_RATE_WINDOW_SECONDS
    for address, attempts in list(_tryon_attempts.items()):
        while attempts and attempts[0] <= cutoff:
            attempts.popleft()
        if not attempts:
            del _tryon_attempts[address]

    attempts = _tryon_attempts.setdefault(client_key, deque())
    if len(attempts) >= TRYON_RATE_LIMIT:
        retry_after = max(1, int(TRYON_RATE_WINDOW_SECONDS - (now - attempts[0]) + 0.999))
        raise HTTPException(
            status_code=429,
            detail={
                "message": "Too many try-on requests. Wait before starting another generation.",
                "code": "TRYON_RATE_LIMITED",
            },
            headers={"Retry-After": str(retry_after)},
        )
    attempts.append(now)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "vestra-ai"}


@app.get("/api/wardrobe")
def get_wardrobe(
    search: str | None = Query(default=None, max_length=100),
    category: str | None = Query(default=None, max_length=50),
    user_id: str = Depends(require_user),
) -> dict[str, Any]:
    starter_kit = ensure_starter_kit(user_id)
    return {
        "items": list_wardrobe_items(search=search, category=category, owner_id=user_id),
        "starter_kit": starter_kit,
    }


@app.post("/api/wardrobe", status_code=201)
def add_wardrobe_item(item: WardrobeItemCreate, user_id: str = Depends(require_user)) -> dict:
    ensure_starter_kit(user_id)
    return {"item": create_wardrobe_item(item.name, item.category, item.color, item.image_url, owner_id=user_id)}


@app.put("/api/wardrobe/{item_id}")
def edit_wardrobe_item(item_id: int, item: WardrobeItemUpdate, user_id: str = Depends(require_user)) -> dict:
    updated = update_wardrobe_item(item_id, item.name, item.category, item.color, item.image_url, owner_id=user_id)
    if updated is None:
        raise HTTPException(status_code=404, detail="That wardrobe item does not exist.")
    return {"item": updated}


@app.delete("/api/wardrobe/{item_id}")
def remove_wardrobe_item(item_id: int, user_id: str = Depends(require_user)) -> dict[str, bool]:
    if not delete_wardrobe_item(item_id, owner_id=user_id):
        raise HTTPException(status_code=404, detail="That wardrobe item does not exist.")
    return {"deleted": True}


@app.get("/api/outfits")
def get_outfits(user_id: str = Depends(require_user)) -> dict[str, Any]:
    starter_kit = ensure_starter_kit(user_id)
    return {"outfits": list_outfits(owner_id=user_id), "starter_kit": starter_kit}


@app.get("/api/outfits/{outfit_id}")
def get_saved_outfit(outfit_id: int, user_id: str = Depends(require_user)) -> dict[str, Any]:
    outfit = get_outfit(outfit_id, owner_id=user_id)
    if outfit is None:
        raise HTTPException(status_code=404, detail="That saved outfit does not exist.")
    return {"outfit": outfit}


@app.post("/api/outfits", status_code=201)
def save_outfit(payload: OutfitCreate, user_id: str = Depends(require_user)) -> dict[str, Any]:
    slots = outfit_slots(payload)
    validate_outfit_slots(slots, user_id)
    return {"outfit": create_outfit(payload.name.strip(), slots, owner_id=user_id)}


@app.put("/api/outfits/{outfit_id}")
def edit_saved_outfit(outfit_id: int, payload: OutfitUpdate, user_id: str = Depends(require_user)) -> dict[str, Any]:
    slots = outfit_slots(payload)
    validate_outfit_slots(slots, user_id)
    outfit = update_outfit(outfit_id, payload.name.strip(), slots, owner_id=user_id)
    if outfit is None:
        raise HTTPException(status_code=404, detail="That saved outfit does not exist.")
    return {"outfit": outfit}


@app.delete("/api/outfits/{outfit_id}")
def remove_saved_outfit(outfit_id: int, user_id: str = Depends(require_user)) -> dict[str, bool]:
    if not delete_outfit(outfit_id, owner_id=user_id):
        raise HTTPException(status_code=404, detail="That saved outfit does not exist.")
    return {"deleted": True}


@app.post("/api/stylist/recommendations")
def get_stylist_recommendations(preferences: StylistPreferences, user_id: str = Depends(require_user)) -> dict[str, Any]:
    """Compose ranked looks from the signed-in account's starter and personal pieces."""

    ensure_starter_kit(user_id)
    return generate_recommendations(
        list_wardrobe_items(owner_id=user_id),
        preferences.occasion,
        preferences.style_preference,
        preferences.colour_preference,
    )


@app.get("/api/stylist/favorites")
def get_stylist_favorites(user_id: str = Depends(require_user)) -> dict[str, list[dict[str, Any]]]:
    return {"favorites": list_favorite_outfits(owner_id=user_id)}


@app.post("/api/stylist/favorites", status_code=201)
def save_stylist_favorite(favorite: FavoriteOutfitCreate, user_id: str = Depends(require_user)) -> dict[str, Any]:
    """Save a server-recomputed recommendation made only from real wardrobe IDs."""

    wardrobe_items = list_wardrobe_items(owner_id=user_id)
    recommendations = generate_recommendations(
        wardrobe_items,
        favorite.occasion,
        favorite.style_preference,
        favorite.colour_preference,
    )["recommendations"]
    requested_ids = sorted(set(favorite.item_ids))
    selected = next(
        (recommendation for recommendation in recommendations if recommendation["item_ids"] == requested_ids),
        None,
    )
    if selected is None:
        raise HTTPException(status_code=422, detail="That outfit is no longer available in your wardrobe.")

    saved = create_favorite_outfit(
        favorite.occasion,
        favorite.style_preference,
        favorite.colour_preference,
        selected["title"],
        selected["explanation"],
        selected["item_ids"],
        selected["items"],
        owner_id=user_id,
    )
    return {"favorite": saved}


async def read_valid_image(upload: UploadFile, field_name: str) -> bytes:
    """Read and validate one user-provided JPEG or PNG upload."""

    content_type = upload.content_type or ""
    signatures = ALLOWED_IMAGE_TYPES.get(content_type)
    if not signatures:
        raise HTTPException(
            status_code=422,
            detail=f"{field_name} must be a JPEG or PNG image.",
        )

    content = await upload.read(MAX_IMAGE_BYTES + 1)
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"{field_name} must be 4 MB or smaller.",
        )
    if not any(content.startswith(signature) for signature in signatures):
        raise HTTPException(
            status_code=422,
            detail=f"{field_name} is not a valid {content_type.removeprefix('image/').upper()} image.",
        )
    return content


@app.post("/api/try-on")
async def try_on(
    request: Request,
    person_image: UploadFile = File(...),
    garment_image: UploadFile = File(...),
    consent: bool = Form(...),
    title: str | None = Form(None),
) -> dict[str, str]:
    """Validate a try-on request and hand it to the isolated provider service."""

    _authorize_try_on_request(request)
    if os.getenv("NEON_AUTH_BASE_URL", "").strip():
        require_user(request)
    _enforce_try_on_rate_limit(request)
    if not consent:
        raise HTTPException(
            status_code=422,
            detail="Consent from a consenting adult is required before trying on a garment.",
        )

    person_bytes = await read_valid_image(person_image, "The adult photo")
    garment_bytes = await read_valid_image(garment_image, "The garment image")

    try:
        async with ClothsyService() as service:
            result = await service.create_try_on(
                person_image=person_bytes,
                person_filename=person_image.filename or "person.jpg",
                person_content_type=person_image.content_type or "image/jpeg",
                garment_image=garment_bytes,
                garment_filename=garment_image.filename or "garment.jpg",
                garment_content_type=garment_image.content_type or "image/jpeg",
                consent=consent,
                title=title or garment_image.filename,
            )
    except ClothsyNotConfiguredError as error:
        message = SAFE_CLOTHSY_ERROR_MESSAGES["CLOTHSY_NOT_CONFIGURED"]
        raise HTTPException(status_code=error.status_code, detail={"message": message, "code": "CLOTHSY_NOT_CONFIGURED"}) from error
    except ClothsyError as error:
        code = error.code if error.code in SAFE_CLOTHSY_ERROR_CODES else "CLOTHSY_ERROR"
        message = SAFE_CLOTHSY_ERROR_MESSAGES.get(code, "The try-on service could not process this request.")
        headers = {"Retry-After": error.retry_after} if error.retry_after else None
        raise HTTPException(status_code=error.status_code, detail={"message": message, "code": code}, headers=headers) from error

    return {"result_url": result.result_url, "tryon_id": result.id}


AUTH_PROXY_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


async def proxy_neon_auth(request: Request, auth_path: str = "") -> Response:
    """Reverse-proxy Managed Better Auth through VESTRA's own origin.

    This keeps the browser session cookie first-party on the VESTRA domain.
    Neon credentials and signing keys remain server-side.
    """
    auth_base_url = os.getenv("NEON_AUTH_BASE_URL", "").strip().rstrip("/")
    if not auth_base_url:
        raise HTTPException(status_code=503, detail="Account authentication is not configured.")

    segments = auth_path.split("/") if auth_path else []
    if any(segment in {".", ".."} or "\\" in segment for segment in segments):
        raise HTTPException(status_code=400, detail="Invalid authentication path.")

    target_url = f"{auth_base_url}/{auth_path}" if auth_path else auth_base_url
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"

    hop_by_hop = {
        "host", "content-length", "connection", "keep-alive",
        "proxy-authenticate", "proxy-authorization", "te",
        "trailers", "transfer-encoding", "upgrade", "accept-encoding",
    }
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower() not in hop_by_hop
    }

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=5.0), follow_redirects=False) as client:
            upstream = await client.request(
                request.method,
                target_url,
                headers=headers,
                content=await request.body(),
            )
    except httpx.HTTPError as error:
        raise HTTPException(
            status_code=502,
            detail="The account service is temporarily unavailable. Please try again.",
        ) from error

    # Strip the Neon host-only domain attribute so the browser stores the
    # session cookie for VESTRA. Re-map a Neon auth-path cookie to the proxy path.
    response_headers: list[tuple[bytes, bytes]] = []
    skipped = {
        b"content-length", b"content-encoding", b"transfer-encoding",
        b"connection", b"keep-alive", b"proxy-authenticate",
        b"proxy-authorization", b"te", b"trailers", b"upgrade",
    }
    for key, value in upstream.headers.raw:
        lower_key = key.lower()
        if lower_key in skipped:
            continue
        if lower_key == b"set-cookie":
            cookie = value.decode("latin-1")
            cookie = re.sub(r";\s*domain=[^;]+", "", cookie, flags=re.IGNORECASE)
            cookie = re.sub(
                r";\s*path=/[^;]*neondb/auth[^;]*",
                "; Path=/api/auth",
                cookie,
                flags=re.IGNORECASE,
            )
            value = cookie.encode("latin-1")
        response_headers.append((key, value))

    response = Response(content=upstream.content, status_code=upstream.status_code)
    response.raw_headers = response_headers
    return response


@app.api_route("/api/auth", methods=AUTH_PROXY_METHODS, include_in_schema=False)
async def neon_auth_proxy_root(request: Request) -> Response:
    return await proxy_neon_auth(request)


@app.api_route("/api/auth/{auth_path:path}", methods=AUTH_PROXY_METHODS, include_in_schema=False)
async def neon_auth_proxy(request: Request, auth_path: str) -> Response:
    return await proxy_neon_auth(request, auth_path)


def frontend_file(path: str) -> FileResponse:
    """Return an existing frontend file without changing API routing."""

    requested = (FRONTEND_PATH / path).resolve()
    if requested.parent != FRONTEND_PATH and FRONTEND_PATH not in requested.parents:
        raise HTTPException(status_code=404, detail="Page not found")
    if requested.is_file():
        return FileResponse(requested)
    return FileResponse(FRONTEND_PATH / "index.html")


@app.get("/", include_in_schema=False)
def serve_homepage() -> FileResponse:
    """Serve the existing frontend homepage at the application root."""

    return frontend_file("index.html")


@app.get("/{path:path}", include_in_schema=False)
def serve_frontend(path: str) -> FileResponse:
    """Serve existing frontend assets while preserving client-side routes."""

    return frontend_file(path)
