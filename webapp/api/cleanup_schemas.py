from typing import Any

from pydantic import BaseModel


class CleanupPreviewRequest(BaseModel):
    scope: dict[str, Any]


class CleanupExecuteRequest(BaseModel):
    preview_token: str
    confirmed: bool = False
