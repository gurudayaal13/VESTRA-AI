"""Neon Managed Better Auth JWT verification for VESTRA API routes."""

from functools import lru_cache
import os
from urllib.parse import urlsplit

import jwt
from fastapi import HTTPException, Request
from jwt import InvalidTokenError, PyJWKClient


def _auth_configuration() -> tuple[str, str, str]:
    base_url = os.getenv("NEON_AUTH_BASE_URL", "").strip().rstrip("/")
    jwks_url = os.getenv("NEON_AUTH_JWKS_URL", "").strip()
    if not base_url:
        raise HTTPException(
            status_code=503,
            detail="Account authentication is not configured on this server yet.",
        )
    if not jwks_url:
        jwks_url = f"{base_url}/.well-known/jwks.json"

    parsed = urlsplit(base_url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise HTTPException(
            status_code=503,
            detail="Account authentication configuration is invalid.",
        )
    issuer = f"{parsed.scheme}://{parsed.netloc}"
    return base_url, jwks_url, issuer


@lru_cache(maxsize=4)
def _jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_jwk_set=True, lifespan=300, timeout=5)


def verify_neon_token(token: str) -> dict:
    """Verify EdDSA signature, issuer, audience, and expiry using Neon JWKS."""
    _, jwks_url, issuer = _auth_configuration()
    client = _jwks_client(jwks_url)
    signing_key = client.get_signing_key_from_jwt(token).key
    claims = jwt.decode(
        token,
        signing_key,
        algorithms=["EdDSA"],
        issuer=issuer,
        audience=issuer,
        options={"require": ["exp", "iss", "aud", "sub"]},
        leeway=10,
    )
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.strip():
        raise InvalidTokenError("Token subject is missing.")
    return claims


def require_user(request: Request) -> str:
    """FastAPI dependency returning the authenticated Neon user ID."""
    authorization = request.headers.get("Authorization", "")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status_code=401,
            detail="Sign in to access your private VESTRA account.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        claims = verify_neon_token(token.strip())
        return claims["sub"]
    except HTTPException:
        raise
    except Exception as error:
        # Never log or return the bearer token.
        raise HTTPException(
            status_code=401,
            detail="Your VESTRA session is invalid or expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error
