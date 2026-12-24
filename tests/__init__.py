"""Shared test dependency overrides for authenticated API route tests."""

from backend.auth import require_user
from backend.main import app

# Unit/API tests use a stable synthetic identity; auth verification has its own tests.
app.dependency_overrides[require_user] = lambda: "test-user"
