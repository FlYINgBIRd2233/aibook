from __future__ import annotations

from fastapi import APIRouter

router = APIRouter()
_HEALTH_FUNCTION = None


@router.get("/api/v1/health")
def health():
    if _HEALTH_FUNCTION is None:
        raise RuntimeError("Health route implementation is not bound")
    return _HEALTH_FUNCTION()


def bind_legacy_health(function):
    global _HEALTH_FUNCTION
    _HEALTH_FUNCTION = function
