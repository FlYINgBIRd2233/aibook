"""Compatibility import for the canonical backend path foundation."""
from backend.novelscope_paths import (
    BACKEND_ROOT,
    CLASSIFICATION_RESOURCE_DIR,
    PROJECT_ROOT,
    classification_resource_path,
    find_project_root,
)

__all__ = [
    "BACKEND_ROOT",
    "CLASSIFICATION_RESOURCE_DIR",
    "PROJECT_ROOT",
    "classification_resource_path",
    "find_project_root",
]
