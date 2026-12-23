"""Backward-compatible import for the Clothsy service boundary."""

from .services.clothsy import ClothsyError, ClothsyNotConfiguredError, ClothsyService, TryOnResult, UploadedImage

__all__ = ["ClothsyError", "ClothsyNotConfiguredError", "ClothsyService", "TryOnResult", "UploadedImage"]
