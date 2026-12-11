"""HTTP transport layer (FastAPI router & Pydantic schemas) for classification."""

from __future__ import annotations

from typing import Any

from app.modules.classification.api.schemas import (
    ClassificationOverviewResponse,
    MlPredictionItem,
    ReclassifyAspirationResponse,
    ValidateClassificationRequest,
    ValidateClassificationResponse,
)

__all__ = [
    "router",
    "ClassificationOverviewResponse",
    "MlPredictionItem",
    "ReclassifyAspirationResponse",
    "ValidateClassificationRequest",
    "ValidateClassificationResponse",
]


def __getattr__(name: str) -> Any:
    # Lazy-load router so importing api.schemas from services never triggers a circular import.
    if name == "router":
        from app.modules.classification.api.router import router

        return router
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
