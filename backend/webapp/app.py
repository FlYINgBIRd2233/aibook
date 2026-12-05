"""NovelScope FastAPI backend for the React/Vite frontend."""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import quote
from novelscope_paths import PROJECT_ROOT

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile, Request
from fastapi.responses import JSONResponse
from fastapi.responses import Response
from pydantic import BaseModel, Field
from fastapi.exceptions import RequestValidationError

from webapp import file_analysis
from webapp import classification_data
from webapp import cleanup
from analysis.ai_service import ai_service
from analysis.deepseek_provider import configuration as deepseek_configuration, register_provider as register_deepseek_provider, ProviderError
from analysis.mock_provider import generate_prose as mock_generate_prose
from analysis import female_relation
from analysis import descriptive
from analysis import content_feature_library
from analysis import standard_feature_analytics
from webapp import content_features
from webapp import workflow
from webapp import tag_taxonomy_admin
from webapp.api import health as health_api
from webapp.api import cleanup as cleanup_api
from webapp.api import analytics as analytics_api
from webapp.api import female_relations as female_relations_api
from webapp.api import platforms as platforms_api


logger = logging.getLogger("novelscope.api")
FEATURE_REPORT_DIR = PROJECT_ROOT / "reports" / "male_content_features_mvp"
_IMPORT_PREVIEW_TOKENS: dict[str, tuple[str, str, str, float]] = {}
_WRITING_GENERATION_LOCK = threading.Lock()
_WRITING_REQUESTS: dict[str, list[float]] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Formal NovelScope data is stored in SQLite. Legacy MySQL workflows are disabled.
    from webapp.unified_categories import MappingConfigurationError, load_mapping
    try:
        load_mapping()
    except MappingConfigurationError:
        # Keep the API reachable so category requests can return a clear 503
        # and recover after a corrected file is restored.
        logger.exception("Unified category mapping failed startup validation")
    yield

app = FastAPI(title="NovelScope API", version="1.2.0", lifespan=lifespan)
app.include_router(standard_feature_analytics.router)
app.include_router(tag_taxonomy_admin.router)
health_api.bind_legacy_health(lambda: _health_impl())
app.include_router(health_api.router)
app.include_router(cleanup_api.router)
app.include_router(analytics_api.router)

class AdminCategoryMappingUpdate(BaseModel):
    expected_mapping_version: str
    mapping: dict[str, Any]

_CATEGORY_MAPPING_LOCK = threading.Lock()

@app.get("/api/v1/admin/category-mapping")
def admin_category_mapping():
    from webapp.unified_categories import DEFAULT_MAPPING_PATH, MappingConfigurationError, load_mapping
    try:
        mapping = load_mapping(DEFAULT_MAPPING_PATH)
    except (OSError, MappingConfigurationError) as exc:
        raise HTTPException(503, f"分类映射配置暂不可用：{exc}") from None
    return {"mapping": mapping, "mapping_version": mapping["mapping_version"], "path_name": DEFAULT_MAPPING_PATH.name}

@app.put("/api/v1/admin/category-mapping")
def update_admin_category_mapping(body: AdminCategoryMappingUpdate):
    """Back up, validate and atomically update the existing unified category JSON."""
    from webapp.unified_categories import (DEFAULT_MAPPING_PATH, MappingConfigurationError,
                                           load_mapping, validate_mapping_sources_against_scope)
    path = DEFAULT_MAPPING_PATH
    with _CATEGORY_MAPPING_LOCK:
        try:
            current = load_mapping(path)
        except (OSError, MappingConfigurationError) as exc:
            raise HTTPException(503, f"当前分类映射不可读取：{exc}") from None
        if body.expected_mapping_version != current["mapping_version"]:
            raise HTTPException(409, "分类映射已被其他操作更新，请刷新后重试。")
        if not isinstance(body.mapping.get("mapping_version"), str) or body.mapping["mapping_version"] == current["mapping_version"]:
            raise HTTPException(422, "保存映射时必须更新 mapping_version。")
        current_ids = {channel: {group.get("unified_subcategory_id") for group in block.get("groups", [])}
                       for channel, block in current.get("channels", {}).items()}
        proposed_ids = {channel: {group.get("unified_subcategory_id") for group in block.get("groups", [])}
                        for channel, block in body.mapping.get("channels", {}).items()
                        if isinstance(block, dict) and isinstance(block.get("groups"), list)}
        if proposed_ids != current_ids:
            raise HTTPException(422, "统一细分类的频道与 ID 集合不可通过映射编辑修改")
        temporary = path.with_name(path.name + ".pending")
        backup = path.with_name(path.name + ".bak-" + str(time.time_ns()))
        try:
            temporary.write_text(json.dumps(body.mapping, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            validated = load_mapping(temporary)
            validate_mapping_sources_against_scope(validated)
            shutil.copy2(path, backup)
            os.replace(temporary, path)
        except (OSError, MappingConfigurationError) as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise HTTPException(422, f"分类映射未保存：{exc}") from None
        except sqlite3.Error as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise HTTPException(503, "分类来源数据暂不可读取，映射未保存。") from exc
        return {"saved": True, "mapping_version": validated["mapping_version"], "backup_name": backup.name}

_ERROR_TEXT = {
    "CSV_ENCODING_UNRECOGNIZED": "\u6587\u4ef6\u7f16\u7801\u65e0\u6cd5\u8bc6\u522b\uff0c\u8bf7\u68c0\u67e5\u6587\u4ef6\u662f\u5426\u4e3a UTF-8 \u6216 GB18030 \u7f16\u7801\u3002",
    "CSV_FORMAT_INVALID": "CSV \u6587\u4ef6\u683c\u5f0f\u5f02\u5e38\uff0c\u8bf7\u68c0\u67e5\u6587\u4ef6\u5185\u5bb9\u53ca\u5206\u9694\u7b26\u3002",
    "CSV_REQUIRED_FIELD_MISSING": "\u6587\u4ef6\u7f3a\u5c11\u5fc5\u8981\u5b57\u6bb5\uff1a\u4f5c\u54c1 ID\uff0c\u8bf7\u68c0\u67e5\u5bfc\u51fa\u8868\u5934\u3002",
    "WORK_ID_INVALID": "\u68c0\u6d4b\u5230\u90e8\u5206\u4f5c\u54c1\u7f3a\u5c11\u6216\u542b\u6709\u65e0\u6548\u7684\u5e73\u53f0\u4f5c\u54c1 ID\uff0c\u8bf7\u68c0\u67e5\u9884\u89c8\u4e2d\u7684\u95ee\u9898\u884c\u3002",
    "WORK_ID_DUPLICATE": "\u68c0\u6d4b\u5230\u91cd\u590d\u4f5c\u54c1 ID\uff0c\u8bf7\u68c0\u67e5\u6587\u4ef6\u4e2d\u7684\u91cd\u590d\u8bb0\u5f55\u3002",
    "RANK_METADATA_CONFLICT": "CSV \u8bc6\u522b\u7ed3\u679c\u4e0e\u5f53\u524d\u9009\u62e9\u7684\u699c\u5355\u4fe1\u606f\u4e0d\u4e00\u81f4\uff0c\u8bf7\u6838\u5bf9\u540e\u786e\u8ba4\u3002",
    "PERIOD_FORMAT_INVALID": "\u699c\u5355\u5468\u671f\u683c\u5f0f\u4e0d\u6b63\u786e\uff0c\u8bf7\u4f7f\u7528\u65e5\u671f\u9009\u62e9\u5668\u91cd\u65b0\u9009\u62e9\u3002",
    "DATABASE_WRITE_FAILED": "\u6570\u636e\u5199\u5165\u5931\u8d25\uff0c\u672c\u6279\u6b21\u672a\u80fd\u5b8c\u6210\u5bfc\u5165\uff0c\u8bf7\u68c0\u67e5\u65e5\u5fd7\u540e\u91cd\u8bd5\u3002",
    "DATABASE_READ_FAILED": "\u76ee\u5f55\u6570\u636e\u8bfb\u53d6\u5931\u8d25\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\u3002",
    "DATABASE_BUSY": "\u6570\u636e\u5e93\u5f53\u524d\u6b63\u5728\u5904\u7406\u5176\u4ed6\u64cd\u4f5c\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\u3002",
    "REQUEST_INVALID": "\u63d0\u4ea4\u7684\u4fe1\u606f\u4e0d\u5b8c\u6574\u6216\u683c\u5f0f\u4e0d\u6b63\u786e\uff0c\u8bf7\u68c0\u67e5\u76f8\u5173\u5b57\u6bb5\u540e\u91cd\u8bd5\u3002",
    "NOT_FOUND": "\u8bf7\u6c42\u7684\u6570\u636e\u4e0d\u5b58\u5728\u6216\u5df2\u88ab\u79fb\u9664\uff0c\u8bf7\u5237\u65b0\u9875\u9762\u540e\u91cd\u8bd5\u3002",
    "REQUEST_CONFLICT": "\u6570\u636e\u72b6\u6001\u5df2\u53d8\u5316\uff0c\u8bf7\u5237\u65b0\u540e\u91cd\u65b0\u64cd\u4f5c\u3002",
    "INTERNAL_ERROR": "\u670d\u52a1\u5668\u5904\u7406\u8bf7\u6c42\u65f6\u53d1\u751f\u5f02\u5e38\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\uff1b\u5982\u6301\u7eed\u53d1\u751f\u8bf7\u8054\u7cfb\u7ba1\u7406\u5458\u3002",
    "AI_PROVIDER_UNAVAILABLE": "\u7f3a\u5c11 DeepSeek \u914d\u7f6e\u6216\u8bf7\u6c42\u5931\u8d25\uff1b\u8bf7\u68c0\u67e5 .env \u4e2d\u7684 NOVELSCOPE_AI_API_KEY \u548c\u7f51\u7edc\u8fde\u63a5\u3002",
    "AI_RATE_LIMITED": "DeepSeek 当前限流或额度不足，请稍后再试。",
    "AI_BALANCE_INSUFFICIENT": "DeepSeek 账户余额或 API 额度不足，请检查账户后重试。",
    "AI_MODEL_INVALID": "DeepSeek 模型配置或请求参数不可用，请检查模型名称和配置。",
    "AI_AUTH_FAILED": "DeepSeek 鉴权失败，请检查本地 API Key 和账号权限。"
}

def _safe_api_error(request: Request, status: int, detail: object) -> tuple[str, str]:
    raw = str(detail or "")
    lower = raw.casefold()
    if request.url.path == "/api/v1/writing/categories" and status == 503:
        return "CATEGORY_LOOKUP_UNAVAILABLE", "分类配置或来源数据暂不可用，请稍后重试。"
    if "/api/v1/writing/generate" in request.url.path and status in (502,503):
        code = "AI_PROVIDER_UNAVAILABLE"
    elif "/api/v1/writing/generate" in request.url.path and status == 402:
        code = "AI_BALANCE_INSUFFICIENT"
    elif "/api/v1/writing/generate" in request.url.path and status == 400:
        code = "AI_MODEL_INVALID"
    elif "/api/v1/writing/generate" in request.url.path and status == 429:
        code = "AI_RATE_LIMITED"
    elif "/api/v1/writing/generate" in request.url.path and status == 401:
        code = "AI_AUTH_FAILED"
    elif "CSV_ENCODING_UNRECOGNIZED" in raw or "encoding" in lower:
        code = "CSV_ENCODING_UNRECOGNIZED"
    elif "database write failed" in lower or "disk i/o error" in lower:
        code = "DATABASE_WRITE_FAILED"
    elif "database is locked" in lower or "database is busy" in lower or "locked" in lower:
        code = "DATABASE_BUSY"
    elif "integrityerror" in lower or "unique constraint" in lower or "duplicate database record" in lower:
        code = "WORK_ID_DUPLICATE"
    elif "period" in lower or "iso week" in lower or "\u5468\u671f" in raw:
        code = "PERIOD_FORMAT_INVALID"
    elif "channel conflicts" in lower:
        code = "RANK_METADATA_CONFLICT"
    elif "malformed csv" in lower or "delimiter" in lower:
        code = "CSV_FORMAT_INVALID"
    elif "platform_work_id" in lower and ("missing" in lower or "required" in lower):
        code = "CSV_REQUIRED_FIELD_MISSING"
    elif "work id" in lower and ("missing" in lower or "invalid" in lower):
        code = "WORK_ID_INVALID"
    elif status == 404:
        code = "NOT_FOUND"
    elif status == 429:
        code = "AI_RATE_LIMITED"
    elif status == 409:
        code = "REQUEST_CONFLICT"
    elif status in (400, 422):
        code = "REQUEST_INVALID"
    elif status >= 500:
        code = "INTERNAL_ERROR"
    else:
        code = "REQUEST_INVALID"
    has_chinese = re.search(r"[\u3400-\u9fff]", raw) is not None
    technical = re.search(r'Traceback|OperationalError|IntegrityError|sqlite|\b[A-Za-z]:\\|(?:^|\s)/[^ ]+|\n\s*File |SELECT |INSERT |UPDATE |DELETE ', raw, re.I)
    message = raw if has_chinese and not technical and len(raw) <= 300 else _ERROR_TEXT.get(code, raw)
    if code in {"CSV_ENCODING_UNRECOGNIZED", "CSV_FORMAT_INVALID", "CSV_REQUIRED_FIELD_MISSING", "WORK_ID_INVALID", "WORK_ID_DUPLICATE", "RANK_METADATA_CONFLICT", "PERIOD_FORMAT_INVALID", "DATABASE_BUSY", "DATABASE_WRITE_FAILED", "INTERNAL_ERROR", "AI_PROVIDER_UNAVAILABLE"}:
        message = _ERROR_TEXT[code]
    return code, message


@app.exception_handler(HTTPException)
async def handle_http_exception(request: Request, exc: HTTPException):
    code, message = _safe_api_error(request, exc.status_code, exc.detail)
    return JSONResponse(status_code=exc.status_code,
                        content={"error_code": code, "message": message, "detail": message},
                        headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def handle_request_validation_error(request: Request, exc: RequestValidationError):
    logger.info("Request validation failed method=%s path=%s errors=%s", request.method, request.url.path, exc.errors())
    if request.url.path == "/api/v1/recommendations/brief":
        errors = []
        for item in exc.errors():
            location = [str(part) for part in item.get("loc", ()) if part not in {"body", "query"}]
            field = ".".join(location) or "request"
            errors.append({"field": field, "code": "invalid_format",
                           "message": _brief_validation_message(field, "invalid_format")})
        return JSONResponse(status_code=422, content={"error_code": "BRIEF_VALIDATION_FAILED",
                            "message": "创作方案未通过校验，请按步骤提示调整。", "field_errors": errors})
    return JSONResponse(status_code=422, content={"error_code": "REQUEST_INVALID",
                        "message": _ERROR_TEXT["REQUEST_INVALID"], "detail": _ERROR_TEXT["REQUEST_INVALID"]})


def _brief_validation_message(field: str, code: str) -> str:
    if field.endswith("channel") and code == "channel_unavailable":
        return "第一版暂未开放女频创作，请选择男频。"
    if field.endswith("channel") or field.endswith("genre") or "unified_subcategory_id" in field:
        return "请先选择有效的题材和统一细分类。"
    if field.endswith("strategy"):
        return "请选择一种有效的创作策略。"
    if "mapping_version" in field or code == "mapping_stale":
        return "分类配置已更新，请重新选择创作方向和策略。"
    if code == "selection_limit" and "platform_original_tags" in field:
        return "一次最多选择15个小标签，请取消部分选择后重试。"
    if code == "selection_limit" and "selected_features" in field:
        return "一次最多选择12个内容特征，请取消部分选择后重试。"
    if "platform_original_tags" in field or "original_tag" in field:
        return "所选小标签已不属于当前推荐范围，请重新获取推荐或调整选择（最多15个）。"
    if "selected_features" in field or "feature" in field:
        return "所选内容特征已不属于当前授权范围，请重新获取推荐或调整选择（最多12个）。"
    if "selected_dimensions" in field:
        return "所选特征维度与当前已选内容特征不匹配，请重新选择。"
    if "target_length" in field:
        return "目标篇幅需为300至5000字。"
    if "user_prompt" in field:
        return "补充要求不能超过4000个字符。"
    if "recommendation_snapshot" in field:
        return "推荐结果已变化，请重新获取推荐后整理方案。"
    return "请检查创作方向、策略和素材选择后重试。"


def _brief_business_validation(exc: ValueError) -> list[dict[str, str]]:
    detail = str(exc)
    lower = detail.casefold()
    if "mapping_version" in lower or "mapping source categories changed" in lower:
        field, code = "creation_context.mapping_version", "mapping_stale"
    elif "platform_original_tags" in lower and ("at most 15" in lower or "no more than 15" in lower):
        field, code = "final_selection.platform_original_tags", "selection_limit"
    elif "selected_features" in lower and ("at most 12" in lower or "no more than 12" in lower):
        field, code = "final_selection.selected_features", "selection_limit"
    elif "strategy" in lower:
        field, code = "creation_context.strategy", "invalid_strategy"
    elif "channel" in lower or "genre" in lower or "subcategory" in lower or "original_category" in lower:
        field, code = "creation_context", "missing_direction"
    elif "tag" in lower:
        field, code = "final_selection.platform_original_tags", "invalid_selection"
    elif "feature" in lower or "dimension" in lower:
        field, code = "final_selection.selected_features", "invalid_selection"
    elif "snapshot" in lower:
        field, code = "recommendation_snapshot", "stale_recommendation"
    else:
        field, code = "request", "invalid_request"
    return [{"field": field, "code": code, "message": _brief_validation_message(field, code)}]


def _nested_brief_validation_errors(body: "BriefRequest") -> list[dict[str, str]]:
    """Validate the current nested contract without tightening legacy flat requests."""
    context = body.creation_context
    if context is None:
        return []
    errors: list[dict[str, str]] = []

    def add(field: str, code: str = "invalid_format") -> None:
        errors.append({"field": field, "code": code, "message": _brief_validation_message(field, code)})

    channel = context.get("channel")
    if channel != "male":
        add("creation_context.channel", "channel_unavailable")
    if not isinstance(context.get("genre"), str) or not context.get("genre", "").strip():
        add("creation_context.genre", "missing_direction")
    if not isinstance(context.get("strategy"), str) or context.get("strategy") not in {"heat", "robust", "innovation", "explore"}:
        add("creation_context.strategy", "invalid_strategy")
    mapped_id = context.get("unified_subcategory_id")
    if isinstance(mapped_id, str) and mapped_id.strip():
        if not isinstance(context.get("mapping_version"), str) or not context.get("mapping_version", "").strip():
            add("creation_context.mapping_version", "mapping_stale")
        sources = context.get("source_categories")
        if not isinstance(sources, list) or not sources or any(
            not isinstance(item, dict) or not isinstance(item.get("platform"), str) or not item.get("platform")
            or not isinstance(item.get("original_category"), str) or not item.get("original_category")
            for item in sources
        ):
            add("creation_context.source_categories", "mapping_stale")
    else:
        if not isinstance(context.get("original_category"), str) or not context.get("original_category", "").strip():
            add("creation_context.original_category", "missing_direction")
        if not isinstance(context.get("original_category_platform"), str) or not context.get("original_category_platform", "").strip():
            add("creation_context.original_category_platform", "missing_direction")
    target_length = context.get("target_length")
    if isinstance(target_length, bool) or not isinstance(target_length, int) or not 300 <= target_length <= 5000:
        add("creation_context.target_length")
    if not isinstance(body.recommendation_snapshot, dict):
        add("recommendation_snapshot", "stale_recommendation")
    if not isinstance(body.final_selection, dict):
        add("final_selection", "invalid_selection")
    else:
        tags = body.final_selection.get("platform_original_tags")
        features = body.final_selection.get("selected_features")
        if not isinstance(tags, list) or any(
            not isinstance(item, dict) or not isinstance(item.get("platform"), str) or not item.get("platform")
            or not isinstance(item.get("tag"), str) or not item.get("tag")
            for item in (tags if isinstance(tags, list) else [])
        ):
            add("final_selection.platform_original_tags", "invalid_selection")
        elif len(tags) > 15:
            add("final_selection.platform_original_tags", "selection_limit")
        if not isinstance(features, list) or any(
            not isinstance(item, dict)
            or item.get("feature_namespace") not in {"legacy", "standard"}
            or not isinstance(item.get("feature_id", item.get("feature_key")), (str, int))
            for item in (features if isinstance(features, list) else [])
        ):
            add("final_selection.selected_features", "invalid_selection")
        elif len(features) > 12:
            add("final_selection.selected_features", "selection_limit")
        selected_dimensions = body.final_selection.get("selected_dimensions", [])
        if not isinstance(selected_dimensions, list) or any(not isinstance(item, str) for item in selected_dimensions):
            add("final_selection.selected_dimensions")
    if not isinstance(body.user_prompt, str):
        add("user_prompt")
    return errors


@app.exception_handler(Exception)
async def handle_unexpected_exception(request: Request, exc: Exception):
    logger.exception("Unhandled API exception method=%s path=%s", request.method, request.url.path)
    if isinstance(exc, sqlite3.OperationalError) and ("locked" in str(exc).casefold() or "busy" in str(exc).casefold()):
        code = "DATABASE_BUSY"
        status = 503
    elif isinstance(exc, sqlite3.Error) and request.method in {"GET", "HEAD"}:
        code = "DATABASE_READ_FAILED"
        status = 503
    elif isinstance(exc, sqlite3.Error):
        code = "DATABASE_WRITE_FAILED"
        status = 500
    else:
        code = "INTERNAL_ERROR"
        status = 500
    return JSONResponse(status_code=status, content={"error_code": code, "message": _ERROR_TEXT[code], "detail": _ERROR_TEXT[code]})



@app.middleware("http")
async def utf8_response_headers(request, call_next):
    response = await call_next(request)
    content_type = response.headers.get("content-type", "")
    if content_type.startswith("application/json") and "charset=" not in content_type.casefold():
        response.headers["content-type"] = "application/json; charset=utf-8"
    return response


@app.get("/api/v1/classification/overview")
def classification_overview():
    return classification_data.overview()


@app.get("/api/v1/classification/catalog")
def classification_catalog():
    return classification_data.classification_catalog()


@app.get("/api/v1/classification/work-catalog")
def classification_work_catalog(channel: str | None = None, platform: str | None = None,
                                q: str | None = None, genre: str | None = None,
                                relation_type: str | None = None, original_category: str | None = None,
                                classification_status: str | None = None,
                                title: str | None = None, author: str | None = None, work_id: str | None = None,
                                unified_subcategory_id: str | None = None, word_min: int | None = Query(default=None, ge=0),
                                word_max: int | None = Query(default=None, ge=0), serial_status: str | None = None,
                                board_name: str | None = None, board_type: str | None = None,
                                rank_min: int | None = Query(default=None, ge=1), rank_max: int | None = Query(default=None, ge=1),
                                captured_from: str | None = None, captured_to: str | None = None,
                                imported_from: str | None = None, imported_to: str | None = None,
                                has_board: str | None = None, tag: str | None = None,
                                standard_dimension: str | None = None, standard_feature: str | None = None,
                                feature_status: str | None = None, quality: str | None = None,
                                sort_by: str = "title", sort_order: str = "ascend",
                                page: int = Query(1, ge=1), page_size: int = Query(20, ge=20, le=100)):
    if page_size not in {20, 50, 100}:
        raise HTTPException(422, "page_size must be 20, 50, or 100")
    filters = {key: value for key, value in locals().items()
               if key not in {"page", "page_size", "sort_by", "sort_order"} and value not in (None, "")}
    try:
        if has_board not in (None, "yes", "no"):
            raise ValueError("has_board must be yes or no")
        if word_min is not None and word_max is not None and word_min > word_max:
            raise ValueError("word_min cannot exceed word_max")
        if rank_min is not None and rank_max is not None and rank_min > rank_max:
            raise ValueError("rank_min cannot exceed rank_max")
        for day in (captured_from, captured_to, imported_from, imported_to):
            if day:
                date.fromisoformat(day)
        return classification_data.admin_work_catalog(filters, page, page_size, sort_by, sort_order)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(503, "classification database is unavailable") from exc


@app.get("/api/v1/admin/works/options")
def admin_work_filter_options():
    try:
        return classification_data.admin_work_filter_options()
    except sqlite3.Error as exc:
        raise HTTPException(503, "work filter options are unavailable") from exc


class AdminWorkExportRequest(BaseModel):
    filters: dict[str, Any] = Field(default_factory=dict)
    granularity: str = "work"


@app.post("/api/v1/admin/works/export.csv")
def admin_work_export(body: AdminWorkExportRequest):
    try:
        content, filename, count = classification_data.admin_work_export(body.filters, body.granularity)
        return Response(content, media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"',
                                 "X-Export-Row-Count": str(count), "X-Export-Granularity": body.granularity})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/v1/classification/exceptions/summary")
def classification_exception_summary(platform: str | None = None):
    try:
        return classification_data.classification_exception_export_summary(platform)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.Error as exc:
        logger.exception("Classification exception export summary failed")
        raise HTTPException(503, "classification data is unavailable") from exc


@app.get("/api/v1/classification/exceptions/export.csv")
def classification_exception_export(platform: str | None = None, export_type: str = "channel_pending"):
    try:
        content, filename, _ = classification_data.classification_exception_export_csv(platform, export_type)
        disposition = f"attachment; filename*=UTF-8''{quote(filename, safe='')}"
        return Response(content, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": disposition})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.Error as exc:
        logger.exception("Classification exception CSV export failed")
        raise HTTPException(503, "classification data is unavailable") from exc


class ClassificationEditRequest(BaseModel):
    channel: str
    male_genre: str | None = None
    female_relation: str | None = None
    female_genre: str | None = None
    evidence: str


class ClassificationBulkEditRequest(ClassificationEditRequest):
    work_pks: list[int] = Field(min_length=1, max_length=100)


class ClassificationChannelRequest(BaseModel):
    channel: str
    evidence: str


@app.put("/api/v1/classification/work-catalog/{work_pk}/channel")
def confirm_classification_channel(work_pk: int, body: ClassificationChannelRequest):
    try:
        return classification_data.confirm_work_channel(work_pk, body.channel, body.evidence)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(422, "classification database is unavailable") from exc


@app.get("/api/v1/classification/work-catalog/{work_pk}")
def classification_work_detail(work_pk: int):
    try:
        return classification_data.classification_work_detail(work_pk)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.put("/api/v1/classification/work-catalog/{work_pk}")
def update_classification_work(work_pk: int, body: ClassificationEditRequest):
    try:
        return classification_data.update_work_classification(work_pk, body.model_dump())
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(422, "数据库无法保存分类，请检查分类表结构") from exc


@app.post("/api/v1/classification/work-catalog/bulk")
def bulk_update_classification_works(body: ClassificationBulkEditRequest):
    try:
        payload = body.model_dump(exclude={"work_pks"})
        return {"items": classification_data.update_work_classifications(body.work_pks, payload), "updated_count": len(set(body.work_pks))}
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(422, "数据库无法保存分类，请检查分类表结构") from exc


@app.get("/api/v1/classification/records")
def classification_records(platform: str | None = None, gender: str | None = None,
                           unified_category_l1: str | None = None, unified_category_l2: str | None = None,
                           board_type: str | None = None, classification_status: str | None = None,
                           q: str | None = None, limit: int = Query(1000, ge=1, le=10000),
                           offset: int = Query(0, ge=0)):
    return classification_data.list_rows(locals(), limit, offset)


@app.get("/api/v1/classification/rank-records")
def classification_rank_records(q: str | None = None, work_id: str | None = None,
                                author: str | None = None, platform: str | None = None, gender: str | None = None,
                                board_name: str | None = None, board_type: str | None = None,
                                rank_category: str | None = None, rank_scope: str | None = None,
                                channel: str | None = None, platform_category: str | None = None,
                                period_type: str | None = None, period_code: str | None = None,
                                board_period: str | None = None, male_genre: str | None = None,
                                female_relation: str | None = None, female_genre: str | None = None,
                                category_l1: str | None = None, category_l2: str | None = None, rank_min: int | None = Query(None, ge=1),
                                rank_max: int | None = Query(None, ge=1),
                                captured_from: str | None = None, captured_to: str | None = None,
                                page: int = Query(1, ge=1), page_size: int = Query(20, ge=20, le=100)):
    filters = {key: value for key, value in locals().items()
               if key not in {"page", "page_size"} and value not in (None, "")}
    if page_size not in {20, 50, 100}:
        raise HTTPException(422, "page_size must be 20, 50, or 100")
    return classification_data.rank_records(filters, page, page_size)


@app.get("/api/v1/classification/rank-record-options")
def classification_rank_record_options():
    return classification_data.rank_record_options()


@app.post("/api/v1/classification/import")
async def classification_import(files: list[UploadFile] = File(...)):
    # Retired bulk import endpoint wrote directly without the preview/confirm flow.
    _legacy_disabled()


def _parse_import_field_mapping(raw_value: str | None) -> dict[str, str] | None:
    if not raw_value:
        return None
    try:
        value = json.loads(raw_value)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, "field_mapping_json must contain a JSON object") from exc
    if not isinstance(value, dict) or any(not isinstance(key, str) or not isinstance(source, str) for key, source in value.items()):
        raise HTTPException(422, "field_mapping_json must map standard field names to source column names")
    return value


def _field_mapping_digest(field_mapping: dict[str, str] | None) -> str:
    payload = {"mode": "automatic", "mapping": {}} if field_mapping is None else {"mode": "manual", "mapping": field_mapping}
    normalized = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@app.post("/api/v1/classification/preview")
async def classification_preview(file: UploadFile = File(...), platform: str | None = Form(default=None),
                                field_mapping_json: str | None = Form(default=None)):
    try:
        content = await file.read()
        field_mapping = _parse_import_field_mapping(field_mapping_json)
        result = classification_data.preview_file(file.filename or "upload.csv", content, platform, field_mapping)
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(content).hexdigest()
        _IMPORT_PREVIEW_TOKENS[token] = (digest, result["platform"], _field_mapping_digest(field_mapping), time.time() + 900)
        result["confirmation_token"] = token
        result["rank_metadata_options"] = {key: list(values) for key, values in classification_data.RANK_METADATA_OPTIONS.items()}
        return result
    except csv.Error as exc:
        raise HTTPException(422, "malformed CSV input") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.Error as exc:
        logger.exception("CSV preview database lookup failed")
        raise HTTPException(503, "database lookup failed") from exc
    finally:
        await file.close()


@app.post("/api/v1/classification/confirm")
async def classification_confirm(file: UploadFile = File(...), platform: str = Form(...),
                                 preview_token: str = Form(...), rank_metadata_json: str = Form(...),
                                 field_mapping_json: str | None = Form(default=None)):
    try:
        content = await file.read()
        digest = hashlib.sha256(content).hexdigest()
        field_mapping = _parse_import_field_mapping(field_mapping_json)
        record = _IMPORT_PREVIEW_TOKENS.get(preview_token)
        if not record or record[3] < time.time() or record[0] != digest or record[1] != platform or record[2] != _field_mapping_digest(field_mapping):
            _IMPORT_PREVIEW_TOKENS.pop(preview_token, None)
            raise HTTPException(409, "\u8bf7\u91cd\u65b0\u9884\u89c8\u5f53\u524d\u6587\u4ef6\u540e\u518d\u786e\u8ba4\u5bfc\u5165\u3002")
        try:
            rank_metadata = __import__("json").loads(rank_metadata_json)
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, "榜单元数据格式无效") from exc
        result = classification_data.import_confirmed(file.filename or "upload.csv", content,
                                                      rank_metadata.get("platform") or platform, rank_metadata, field_mapping)
        _IMPORT_PREVIEW_TOKENS.pop(preview_token, None)
        descriptive._cached_overview.cache_clear()
        result["overview"] = classification_data.overview()
        return result
    except HTTPException:
        raise
    except sqlite3.IntegrityError as exc:
        logger.exception("CSV import violated a database constraint")
        raise HTTPException(409, "duplicate database record") from exc
    except sqlite3.OperationalError as exc:
        logger.exception("CSV import database operation failed")
        if "locked" in str(exc).casefold() or "busy" in str(exc).casefold():
            raise HTTPException(503, "database is locked") from exc
        raise HTTPException(500, "database write failed") from exc
    except sqlite3.Error as exc:
        logger.exception("CSV import database write failed")
        raise HTTPException(500, "database write failed") from exc
    except (ValueError, csv.Error) as exc:
        if isinstance(exc, csv.Error):
            raise HTTPException(422, "malformed CSV input") from exc
        raise HTTPException(422, str(exc)) from exc
    finally:
        await file.close()


@app.get("/api/v1/classification/batches")
def classification_batches():
    db = classification_data._connect_export_readonly()
    try:
        return {"items": [dict(row) for row in db.execute("SELECT * FROM import_batches ORDER BY batch_id DESC") ]}
    finally:
        db.close()


@app.get("/api/v1/classification/batches/{batch_id}")
def classification_batch_detail(batch_id: int):
    db = classification_data._connect_export_readonly()
    try:
        row = db.execute("SELECT * FROM import_batches WHERE batch_id=?", (batch_id,)).fetchone()
        if not row:
            raise HTTPException(404, "导入批次不存在")
        item = dict(row)
        item["records"] = [dict(r) for r in db.execute(
            "SELECT rank_appearance_id,work_pk,board_name,board_type,board_period,rank_category,rank_scope,channel,platform_category,period_type,period_code,platform_rank_url,platform_rank_code,rank_position,captured_at,source_sheet,source_row FROM rank_appearances WHERE batch_id=? ORDER BY source_sheet,source_row",
            (batch_id,),
        )]
        for record in item["records"]:
            record["rank_category"] = classification_data.canonical_rank_category(record.get("rank_category")) or record.get("rank_category")
            record["board_type"] = classification_data.canonical_rank_category(record.get("board_type")) or record.get("board_type")
        if item.get("rank_metadata_json"):
            try:
                metadata = __import__("json").loads(item["rank_metadata_json"])
                metadata["rank_category"] = classification_data.canonical_rank_category(metadata.get("rank_category")) or metadata.get("rank_category")
                item["rank_metadata_json"] = __import__("json").dumps(metadata, ensure_ascii=False)
            except (ValueError, TypeError):
                pass
        return item
    finally:
        db.close()


@app.get("/api/v1/classification/records/{appearance_id}")
def classification_record_detail(appearance_id: int):
    for row in classification_data.list_rows(limit=100000)["items"]:
        if row["appearance_id"] == appearance_id:
            return row
    raise HTTPException(404, "作品榜單記錄不存在")


class ClassificationExportRequest(BaseModel):
    filters: dict[str, str | None] = Field(default_factory=dict)
    field_ids: list[str] = Field(default_factory=list)
    granularity: str = "work"


@app.get("/api/v1/classification/export/options")
def classification_export_options():
    return classification_data.custom_export_options()


@app.post("/api/v1/classification/export/preview")
def classification_export_preview(body: ClassificationExportRequest):
    try:
        return classification_data.custom_export_preview(body.filters, body.field_ids, body.granularity)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/v1/classification/export/custom")
def classification_export_custom(body: ClassificationExportRequest):
    try:
        content, filename, _ = classification_data.custom_export_csv(body.filters, body.field_ids, body.granularity)
        return Response(content, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/v1/classification/export")
def retired_classification_export():
    raise HTTPException(410, "\u56fa\u5b9a\u5b57\u6bb5\u5bfc\u51fa\u5df2\u505c\u7528\uff0c\u8bf7\u4f7f\u7528\u5206\u7c7b\u5bfc\u51fa\u5de5\u4f5c\u533a\u3002")


@app.get("/")
def index():
    ui_port = os.environ.get("NOVELSCOPE_UI_PORT", "5173")
    return {"service": "NovelScope API", "interface": "React + Vite", "frontend_url": f"http://127.0.0.1:{ui_port}/", "api_docs": "/docs"}


def _health_impl():
    try:
        db = classification_data.connect()
        try:
            result = db.execute("PRAGMA quick_check").fetchone()[0]
            if result != "ok":
                raise sqlite3.DatabaseError(str(result))
        finally:
            db.close()
        return {"status": "ok", "database": "connected", "database_engine": "SQLite"}
    except sqlite3.Error as exc:
        return JSONResponse(status_code=503, content={"status": "degraded", "database": "unavailable", "error": str(exc)})


class ConfirmUpdateRequest(BaseModel):
    confirmed: bool = False

class FeatureReviewRequest(BaseModel):
    action: str
    reviewer: str = "local-user"
    note: str = ""

class FeatureBulkReviewRequest(BaseModel):
    action: str
    reviewer: str = "local-user"
    note: str = ""
    items: list[dict[str, str]] = Field(default_factory=list, max_length=200)

@app.get("/api/v1/features")
def features_list(status: str = "pending", q: str = "", dimension: str = "", limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    if status not in {"pending", "approved", "rejected"}: raise HTTPException(400, "invalid status")
    return content_features.feature_list(status,q,dimension,limit,offset)

@app.get("/api/v1/features/reviews")
def features_reviews(limit: int = Query(100,ge=1,le=500)):
    return {"items":content_features.history(limit)}

@app.get("/api/v1/features/cooccurrence")
def feature_cooccurrence(dimension: str = "", min_count: int = Query(1,ge=1)): return content_features.analytics(min_count,dimension)

@app.get("/api/v1/features/{feature_id}")
def features_detail(feature_id: str):
    result=content_features.detail(feature_id)
    if not result: raise HTTPException(404,"feature not found")
    return result

@app.post("/api/v1/features/{feature_id}/review")
def feature_review(feature_id: str, body: FeatureReviewRequest):
    try:return content_features.review("feature",feature_id,body.action,body.reviewer,body.note)
    except (ValueError,LookupError) as exc: raise HTTPException(400 if isinstance(exc,ValueError) else 404,str(exc))

@app.post("/api/v1/features/relations/{relation_id}/review")
def relation_review(relation_id: int, body: FeatureReviewRequest):
    try:return content_features.review("relation",relation_id,body.action,body.reviewer,body.note)
    except (ValueError,LookupError) as exc: raise HTTPException(400 if isinstance(exc,ValueError) else 404,str(exc))

@app.post("/api/v1/features/reviews/bulk")
def feature_bulk_review(body: FeatureBulkReviewRequest):
    if body.action not in {"approved","rejected"}: raise HTTPException(400,"invalid action")
    results=[]
    for item in body.items:
      try: results.append(content_features.review(item.get("type","feature"),item.get("id",""),body.action,body.reviewer,body.note))
      except Exception as exc: results.append({"target_type":item.get("type"),"target_id":item.get("id"),"error":str(exc)})
    return {"results":results,"success_count":sum("error" not in x for x in results)}

class RecommendationSaveRequest(BaseModel):
    channel: str = "all"
    genre: str = ""
    strategy: str
    filters: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any]
    brief: str = ""
    test_mode: bool = False

class BriefRequest(BaseModel):
    strategy: str = "heat"
    dimension: str = ""
    genre: str = ""
    original_category: str = ""
    original_category_platform: str = ""
    platform_original_tags: list[Any] = Field(default_factory=list)
    selected_features: list[dict[str, Any]] = Field(default_factory=list)
    target_length: int = Field(default=1500, ge=300, le=5000)
    channel: str = "all"
    test_mode: bool = False
    user_requirements: str = Field(default="", max_length=4000)
    recommendation: dict[str, Any] = Field(default_factory=dict)
    selected_dimensions: list[str] = Field(default_factory=list)
    creation_context: dict[str, Any] | None = None
    recommendation_snapshot: dict[str, Any] | None = None
    final_selection: dict[str, Any] | None = None
    user_prompt: str | None = Field(default=None, max_length=4000)

@app.get("/api/v1/features/analytics/frequency")
def feature_frequency(): return content_features.analytics()["frequency"]


@app.get("/api/v1/recommendations")
def recommendations(strategy: str = "heat", dimension: str = "", genre: str = "", original_category: str = "", original_category_platform: str = "", limit: int = Query(5,ge=1,le=30), channel: str = "all", test_mode: bool = False):
    if channel not in {"male","female","all"}: raise HTTPException(422,"invalid channel")
    try:return content_features.recommend(strategy,dimension,limit,channel,test_mode,genre=genre,original_category=original_category,require_scope=bool(genre or original_category),original_category_platform=original_category_platform)
    except ValueError as exc: raise HTTPException(400,str(exc))

@app.get("/api/v1/writing/categories")
def writing_categories(channel: str = Query(...), genre: str = Query(default=""),
                       include_unmapped: bool = Query(default=False)):
    from webapp import unified_categories
    try:
        return unified_categories.categories_for_channel(channel, genre=genre or None, include_unmapped=include_unmapped)
    except unified_categories.MappingConfigurationError as exc:
        logger.exception("Unified category mapping configuration is invalid")
        raise HTTPException(503, "分类配置暂不可用，请检查配置文件后重试。") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.Error as exc:
        logger.exception("Unified category query could not read source classification data")
        raise HTTPException(503, "分类配置可用，但未映射来源数据暂时不可读取。") from exc

@app.get("/api/v1/admin/original-category-stats")
def admin_original_category_stats(channel: str = Query(default=""), platform: str = Query(default=""),
                                  mapping_status: str = Query(default=""),
                                  identity: list[str] = Query(default=[])):
    """Read filtered original-category coverage without joining appearance rows into counts."""
    from webapp import unified_categories
    try:
        identities = set()
        for raw in identity:
            value = json.loads(raw)
            if not isinstance(value, list) or len(value) != 3 or not all(isinstance(part, str) for part in value):
                raise ValueError("invalid category identity")
            identities.add(tuple(value))
        return unified_categories.source_category_statistics(
            channel, platform=platform, mapping_status=mapping_status,
            identities=identities or None)
    except unified_categories.MappingConfigurationError as exc:
        logger.info("Original category stats unavailable because mapping configuration is missing: %s", exc)
        raise HTTPException(503, "分类映射配置未配置或不可读取；请恢复权威配置后重试。") from None
    except unified_categories.SourceCategoryDataError as exc:
        logger.exception("Original category coverage source data could not be read")
        raise HTTPException(503, "分类映射配置可用，但作品分类来源数据暂不可读取。") from exc
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except sqlite3.Error as exc:
        logger.exception("Original category coverage could not be read")
        raise HTTPException(503, "原始分类覆盖数据暂时不可读取。") from exc


class WritingOptionsRequest(BaseModel):
    channel: str = "male"
    genre: str = ""
    original_category: str = ""
    original_category_platform: str = ""
    strategy: str = "heat"
    test_mode: bool = False
    dimension: str = ""
    unified_subcategory_id: str = ""
    mapping_version: str = ""

@app.post("/api/v1/writing/options")
def writing_options(body: WritingOptionsRequest):
    try: return content_features.writing_options(**body.model_dump())
    except (ValueError, LookupError) as exc: raise HTTPException(422,str(exc))
    except PermissionError as exc: raise HTTPException(403,str(exc))

WRITING_STYLE_OPTIONS = {
    "\u723d\u611f\u53cd\u51fb\u578b",
    "\u60ac\u5ff5\u53cd\u8f6c\u578b",
    "\u7ec6\u817b\u60c5\u611f\u578b",
    "\u8f7b\u677e\u5e7d\u9ed8\u578b",
    "\u9ad8\u80fd\u5feb\u8282\u594f\u578b",
    "\u60ac\u7591\u538b\u8feb\u578b",
    "\u6e29\u6696\u6cbb\u6108\u578b",
    "\u73b0\u5b9e\u624e\u5fc3\u578b",
    "\u7b2c\u4e00\u4eba\u79f0\u503e\u8bc9\u578b",
    "\u5bf9\u8bdd\u63a8\u52a8\u578b",
    "\u9ed1\u8272\u5e7d\u9ed8\u578b",
    "\u7535\u5f71\u753b\u9762\u611f",
}

def validate_writing_styles(styles):
    if not isinstance(styles, list) or len(styles) > 3:
        raise ValueError("writing_styles must contain at most three styles")
    if any(not isinstance(item, str) or item not in WRITING_STYLE_OPTIONS for item in styles):
        raise ValueError("writing_styles contains an unsupported style")
    if len(set(styles)) != len(styles):
        raise ValueError("writing_styles cannot contain duplicates")
    return list(styles)


class GenerateRequest(BaseModel):
    configuration: dict[str, Any] = Field(default_factory=dict)
    user_requirements: str = ""
    creation_context: dict[str, Any] | None = None
    recommendation_snapshot: dict[str, Any] | None = None
    final_selection: dict[str, Any] | None = None
    user_prompt: str | None = Field(default=None, max_length=4000)
    writing_styles: list[str] = Field(default_factory=list, max_length=3)

@app.post("/api/v1/writing/generate")
def writing_generate(body: GenerateRequest, request: Request):
    config=dict(body.configuration or {})
    try:
        styles=validate_writing_styles(body.writing_styles)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    config["writing_styles"] = styles
    nested_context=body.creation_context or config.pop("creation_context",None)
    nested_selection=body.final_selection or config.pop("final_selection",None)
    snapshot=body.recommendation_snapshot or config.pop("recommendation_snapshot",None)
    prompt=body.user_prompt if body.user_prompt is not None else config.get("user_prompt")
    if prompt is not None and body.user_requirements and prompt != body.user_requirements:
        raise HTTPException(422,"conflicting user_prompt and user_requirements")
    if prompt is None: prompt=body.user_requirements or config.get("user_requirements","")
    if nested_context:
        for key,value in nested_context.items():
            if key in config and config[key] != value:
                raise HTTPException(422,f"conflicting creation_context field: {key}")
            config[key]=value
    if nested_selection:
        nested_tags=nested_selection.get("platform_original_tags",[])
        nested_features=nested_selection.get("selected_features",[])
        nested_dimensions=nested_selection.get("selected_dimensions")
        if "original_tag_sources" in config and config["original_tag_sources"] != nested_tags:
            raise HTTPException(422,"conflicting final_selection platform_original_tags")
        if "features" in config and config["features"] != nested_features:
            raise HTTPException(422,"conflicting final_selection selected_features")
        if nested_dimensions is not None and "selected_dimensions" in config and config["selected_dimensions"] != nested_dimensions:
            raise HTTPException(422,"conflicting final_selection selected_dimensions")
        config["original_tag_sources"]=nested_tags
        config["original_tags"]=[item.get("tag") for item in nested_tags if isinstance(item,dict)]
        config["features"]=nested_features
        if nested_dimensions is not None:
            config["selected_dimensions"]=nested_dimensions
    if snapshot is not None and not isinstance(snapshot,dict):
        raise HTTPException(422,"recommendation_snapshot must be an object")
    config["recommendation_snapshot"]=snapshot
    config["final_selection"]=nested_selection or {"platform_original_tags":config.get("original_tag_sources",[]),"selected_features":config.get("features",[])}
    config["user_prompt"]=prompt
    if config.get("test_mode"):
        raise HTTPException(422,"\u8bd5\u9a8c\u6a21\u5f0f\u6570\u636e\u4e0d\u80fd\u7528\u4e8e\u6b63\u5f0f\u77ed\u6587\u751f\u6210")
    channel=config.get("channel"); genre=config.get("genre"); original_category=config.get("original_category")
    mapped_id=config.get("unified_subcategory_id",""); mapped_version=config.get("mapping_version","")
    if mapped_id and original_category:
        raise HTTPException(422,"mapped creation scope cannot include legacy original_category")
    if mapped_id:
        original_category=config.get("display_name","")
    if channel not in {"male","female"} or not genre or not (original_category or mapped_id):
        raise HTTPException(422,"\u751f\u6210\u5fc5\u987b\u63d0\u4f9b\u9891\u9053\u3001\u7edf\u4e00\u4e00\u7ea7\u9898\u6750\u548c\u5b50\u5206\u7c7b")
    if nested_context and not mapped_id and not config.get("original_category_platform"):
        raise HTTPException(422,"creation_context.original_category_platform is required")
    if config.get("strategy") not in {"heat","robust","innovation","explore"}: raise HTTPException(422,"invalid creation strategy")
    try: target_length=int(config.get("target_length",1500))
    except (TypeError,ValueError): raise HTTPException(422,"target_length must be an integer between 300 and 5000") from None
    if not 300 <= target_length <= 5000: raise HTTPException(422,"target_length must be between 300 and 5000 characters")
    config["target_length"]=target_length
    try:
        # Load the full authorized feature set in the selected work scope, then
        # validate chosen dimensions independently from the unified genre.
        mapped_options_args={"unified_subcategory_id":mapped_id,"mapping_version":mapped_version} if mapped_id else {}
        authorized=content_features.writing_options(channel,genre,"" if mapped_id else original_category,config.get("strategy","heat"),False,"",config.get("original_category_platform", ""),include_recommendations=False,**mapped_options_args)
    except (ValueError, LookupError) as exc:
        raise HTTPException(422,str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403,str(exc)) from exc
    if mapped_id and config.get("source_categories") and config["source_categories"] != authorized.get("source_categories"):
        raise HTTPException(409,"mapping source categories changed; refresh Options and Brief")
    if mapped_id and isinstance(snapshot, dict):
        snapshot_context=snapshot.get("creation_context") or {}
        if any(snapshot_context.get(key) != value for key,value in (("unified_subcategory_id",mapped_id),("mapping_version",mapped_version))):
            raise HTTPException(409,"recommendation snapshot does not match the current mapped scope")
        if snapshot_context.get("source_categories") and snapshot_context["source_categories"] != authorized.get("source_categories"):
            raise HTTPException(409,"recommendation snapshot source categories changed; refresh Options and Brief")
    if mapped_id:
        config["source_categories"]=authorized.get("source_categories",[])
        config["display_name"]=authorized.get("display_name","")
    if not authorized.get("sample_size"):
        raise HTTPException(422,"\u9009\u5b9a\u7684\u9891\u9053\u3001\u9898\u6750\u548c\u539f\u59cb\u5206\u7c7b\u65e0\u53ef\u7528\u4f5c\u54c1\u6837\u672c")
    def feature_identity(item):
        namespace=item.get("feature_namespace") or ("legacy" if item.get("feature_key") is not None else None)
        ident=item.get("feature_id",item.get("feature_key"))
        if namespace not in {"legacy","standard"} or ident is None:
            return None
        return namespace,str(ident)
    allowed={feature_identity(x):x for x in authorized.get("features",[]) if feature_identity(x)}
    requested=config.get("features",[])
    if not isinstance(requested,list) or len(requested)>12: raise HTTPException(422,"select no more than 12 approved features")
    requested_identities=[]
    for item in requested:
        if not isinstance(item,dict):
            raise HTTPException(422,"selected feature identity is invalid")
        namespace=item.get("feature_namespace")
        ident=item.get("feature_id")
        # Backward compatibility is deliberately limited to the old namespace.
        if namespace is None and item.get("feature_key") is not None:
            namespace="legacy"; ident=item.get("feature_key")
        identity=(namespace,str(ident)) if namespace in {"legacy","standard"} and ident is not None else None
        if identity not in allowed:
            raise HTTPException(422,"selected feature is outside the current authorized scope")
        requested_identities.append(identity)
    if len(set(requested_identities))!=len(requested_identities):
        raise HTTPException(422,"duplicate selected feature")
    if any(identity not in allowed for identity in requested_identities):
        raise HTTPException(422,"\u9009\u4e2d\u7684\u4e03\u7ef4\u7279\u5f81\u4e0d\u5c5e\u4e8e\u5f53\u524d\u6b63\u5f0f\u7b5b\u9009\u6216\u672a\u901a\u8fc7\u5ba1\u6838")
    normalized=[]
    for namespace,ident in requested_identities:
        candidate=allowed[(namespace,ident)]
        item={"name":candidate["feature_name"],"dimension":candidate["dimension"],
              "tier1_name":candidate.get("tier1_name"),"tier2_id":candidate.get("tier2_id"),
              "tier2_name":candidate.get("tier2_name")}
        if namespace=="legacy":
            item["feature_key"]=candidate.get("feature_key",ident)
        else:
            item.update({"feature_id":candidate.get("feature_id",ident),"feature_namespace":"standard"})
        normalized.append(item)
    config["features"]=normalized
    requested_dimensions=config.get("selected_dimensions",[])
    permitted_dimensions=set(authorized.get("dimensions",[]))
    if not isinstance(requested_dimensions,list) or any(x not in permitted_dimensions for x in requested_dimensions): raise HTTPException(422,"selected dimensions must match the authorized selected features")
    config["selected_dimensions"]=list(dict.fromkeys([*requested_dimensions,*[x["dimension"] for x in config["features"]]]))
    tag_counts={x["name"]:x for x in authorized.get("original_tags",[])}
    if not isinstance(config.get("original_tags",[]),list) or len(config.get("original_tags",[]))>15 or any(t not in tag_counts for t in config.get("original_tags",[])):
        raise HTTPException(422,"\u9009\u4e2d\u7684\u5e73\u53f0\u539f\u59cb\u6807\u7b7e\u4e0d\u5c5e\u4e8e\u5f53\u524d\u6837\u672c")
    if "original_tag_sources" in config:
        sources=config.get("original_tag_sources")
        allowed_sources={(x.get("platform"),x.get("name")) for x in authorized.get("original_tags",[])}
        if not isinstance(sources,list) or len(sources)>15 or any(not isinstance(x,dict) or (x.get("platform"),x.get("tag")) not in allowed_sources for x in sources):
            raise HTTPException(422,"\u539f\u59cb\u6807\u7b7e\u5e73\u53f0\u6765\u6e90\u4e0d\u5c5e\u4e8e\u5f53\u524d\u6837\u672c")
        if sorted(x.get("tag") for x in sources)!=sorted(config.get("original_tags",[])) or len({(x.get("platform"),x.get("tag")) for x in sources})!=len(sources):
            raise HTTPException(422,"\u539f\u59cb\u6807\u7b7e\u6765\u6e90\u4e0e\u9009\u4e2d\u6807\u7b7e\u4e0d\u4e00\u81f4")
        config["original_tag_sources"]=[{"platform":x["platform"],"tag":x["tag"]} for x in sources]
    selected_keys=set(requested_identities)
    selected_tag_sources, selected_feature_brief = content_features.resolve_final_creation_selections({
        "channel":channel,"genre":genre,"original_category":original_category,
        "original_category_platform":config.get("original_category_platform", ""),
        "platform_original_tags":config.get("original_tag_sources",config.get("original_tags",[])),
        "selected_features":config.get("features",[])
    }, authorized)
    config["original_tag_sources"]=selected_tag_sources
    config["original_tags"]=[x["tag"] for x in selected_tag_sources]
    authorized_by_identity={(x.get("feature_namespace") or "legacy",str(x.get("feature_id",x.get("feature_key")))):x for x in authorized.get("features",[])}
    recommendation_snapshot_features={str(x.get("feature_id")):x for x in (snapshot or {}).get("feature_recommendations",[]) if isinstance(x,dict) and x.get("feature_id") is not None} if isinstance(snapshot,dict) else {}
    config["selected_feature_context"]=[]
    for selected in selected_feature_brief:
        source=authorized_by_identity[(selected["feature_namespace"],str(selected["feature_id"]))]
        recommendation=recommendation_snapshot_features.get(str(selected["feature_id"]),{})
        support_count=int(source.get("work_count",0) or 0)
        period_count=int(recommendation.get("period_count",0) or 0)
        evidence_level="limited" if support_count<3 or (config.get("strategy")=="robust" and period_count<2) else "supported"
        strategy_reason={
            "heat":"Popular-sample representative candidate; coverage is not a market preference claim.",
            "robust":"Robust-strategy candidate; limited persistence evidence must not be described as long-term stability.",
            "innovation":"New-book versus mature-popular difference candidate; rarity alone is not innovation.",
            "explore":"Recent observation candidate; one work is an observation, not a validated trend.",
        }.get(config.get("strategy"),"User-selected creative material.")
        config["selected_feature_context"].append({**selected,
            "tier1_name":source.get("tier1_name"),"tier2_id":source.get("tier2_id"),
            "tier2_name":source.get("tier2_name"),"support_count":support_count,
            "coverage_rate":round(support_count/max(1,int(authorized.get("sample_size",0))),4),
            "recommendation_reason":str(recommendation.get("recommendation_reason") or strategy_reason)[:160],
            "evidence_level":str(recommendation.get("evidence_level") or evidence_level)[:32],
            "evidence":source.get("evidence_text") or "",
            "source_titles":[x for x in str(source.get("source_titles") or "").split(",") if x][:4],
            "coverage_count":support_count,"scope_sample_size":authorized.get("sample_size",0)})
    requirements=prompt or ""
    if not isinstance(requirements,str) or len(requirements)>4000: raise HTTPException(422,"user_prompt must be text of at most 4000 characters")
    config["user_requirements"]=requirements
    sample_metadata=(snapshot or {}).get("sample_metadata",{}) if isinstance(snapshot,dict) else {}
    config["structured_brief"]={"channel":channel,"genre":genre,"original_category":original_category,"strategy":config["strategy"],"writing_styles":list(styles),"original_tags":list(config.get("original_tags",[])),"original_tag_sources":list(config.get("original_tag_sources",[])),"selected_dimensions":list(config["selected_dimensions"]),"features":list(config["selected_feature_context"]),"user_requirements":requirements,"market_evidence_note":"Sample coverage describes only the current scope, not audience preference, market heat, or causality. Use source works only to understand abstractions; do not reproduce their expression.","sample_evidence":{"scope_sample_size":authorized.get("sample_size",0),"ranked_unique_work_count":sample_metadata.get("ranked_unique_work_count"),"source_rank_work_counts":sample_metadata.get("source_rank_work_counts",{}),"evidence_note":"Recommendation snapshot explains material provenance. Mark limited evidence; do not infer long-term trends."},"target_length":target_length}
    config["structured_brief"]["original_category_platform"]=config.get("original_category_platform", "")
    if mapped_id:
        config["structured_brief"].update({"unified_subcategory_id":mapped_id,"mapping_version":mapped_version,"display_name":config.get("display_name",original_category),"source_categories":config.get("source_categories",[])})
    config["final_selection"]={"platform_original_tags":list(selected_tag_sources),"selected_features":selected_feature_brief,"selected_dimensions":list(config["selected_dimensions"])}
    config["user_prompt"]=requirements
    config["structured_brief"]["final_selection"]=config["final_selection"]
    config["structured_brief"]["user_prompt"]=requirements
    config["structured_brief"]["recommendation_snapshot"]=snapshot
    provider = os.getenv("NOVELSCOPE_AI_PROVIDER", "deepseek").strip().lower()
    if provider not in {"deepseek", "mock"}:
        raise HTTPException(503,"AI Provider 配置无效，请将 NOVELSCOPE_AI_PROVIDER 设为 deepseek 或 mock。")
    if provider == "deepseek":
        if not deepseek_configuration()["api_key"]:
            raise HTTPException(503,"AI 未配置。请在项目本地 .env 设置 NOVELSCOPE_AI_API_KEY，然后重启服务。")
        register_deepseek_provider(ai_service)
    else:
        ai_service.register("generate_prose", mock_generate_prose)
    client_key=request.client.host if request.client else "unknown"
    now=time.monotonic()
    recent=[t for t in _WRITING_REQUESTS.get(client_key,[]) if now-t<60]
    if len(recent)>=5: raise HTTPException(429,"生成请求过于频繁，请稍后再试。")
    if not _WRITING_GENERATION_LOCK.acquire(blocking=False): raise HTTPException(409,"当前已有生成任务进行中，请等待完成后再提交。")
    _WRITING_REQUESTS[client_key]=recent+[now]
    try:
        service_result=ai_service.run("generate_prose", configuration_data=config, user_requirements=requirements)
    except ProviderError as exc:
        status=429 if exc.http_status==429 else 401 if exc.http_status in (401,403) else 402 if exc.http_status==402 else 400 if exc.http_status in (400,404) else 503 if exc.retryable or (exc.http_status and exc.http_status>=500) else 502
        raise HTTPException(status,str(exc)) from None
    except Exception:
        logger.exception("DeepSeek generation failed")
        raise HTTPException(502,"DeepSeek API \u8bf7\u6c42\u5931\u8d25\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\uff1b\u8bf7\u68c0\u67e5\u672c\u5730\u670d\u52a1\u65e5\u5fd7\u3002") from None
    finally: _WRITING_GENERATION_LOCK.release()
    if service_result.get("status") != "complete" or not service_result.get("result"):
        raise HTTPException(503,"DeepSeek Provider 尚未就绪，请检查本地 .env 配置。")
    result=service_result["result"]
    prose=result.get("text") if isinstance(result,dict) else None
    char_count=sum(not c.isspace() for c in prose) if isinstance(prose,str) else 0
    if not isinstance(prose,str) or not prose.strip(): raise HTTPException(502,"模型返回空内容，未生成可保存的短文。")
    if char_count < int(target_length*.60): raise HTTPException(502,f"生成内容仅 {char_count} 字符，明显短于目标篇幅；未生成可保存的完整短文。")
    from analysis.generation_quality import evaluate_generated_text
    selected_reference_texts=[str(allowed.get(identity,{}).get("description") or "") for identity in requested_identities]
    result["quality_checks"]=evaluate_generated_text(prose,config.get("structured_brief",{}),selected_reference_texts)
    result.setdefault("character_count",char_count); result.setdefault("target_length",target_length); result.setdefault("length_status","acceptable")
    result.setdefault("elapsed_ms",None); result.setdefault("usage",{"source":"unavailable"})
    return {"status":"complete","action":"generate_prose","result":result,"configuration":config,"source":"mock" if provider == "mock" else "deepseek_api"}

@app.get("/api/v1/writing/provider-status")
def writing_provider_status():
    status=deepseek_configuration()
    provider=os.getenv("NOVELSCOPE_AI_PROVIDER", "deepseek").strip().lower()
    return {"provider":provider,"configured":provider == "mock" or (provider == "deepseek" and bool(status["api_key"])),"base_url":status["base_url"],"model":"mock-local" if provider == "mock" else status["model"]}

class WritingWorkRequest(BaseModel):
    title: str
    body: str
    channel: str
    genre: str
    original_category: str = ""
    strategy: str
    configuration: dict[str, Any] = Field(default_factory=dict)
    model_name: str = ""

@app.get("/api/v1/writing/works")
def writing_works_list(): return {"items":content_features.list_writing_works()}

@app.post("/api/v1/writing/works")
def writing_works_save(body: WritingWorkRequest):
    payload=body.model_dump()
    mapping_context=payload.get("configuration",{}).get("creation_context",{})
    if not payload.get("original_category") and mapping_context.get("unified_subcategory_id"):
        payload["original_category"]=mapping_context.get("display_name","")
    try:return content_features.save_writing_work(payload)
    except (KeyError,ValueError) as exc:raise HTTPException(422,"Invalid writing work") from exc

@app.get("/api/v1/writing/works/{work_id}")
def writing_works_get(work_id: int):
    row=content_features.get_writing_work(work_id)
    if not row:raise HTTPException(404,"writing work not found")
    return row

class WritingWorkUpdateRequest(BaseModel):
    title: str
    body: str
    configuration: dict[str, Any] | None = None
    model_name: str | None = None

@app.patch("/api/v1/writing/works/{work_id}")
def writing_works_update(work_id: int, body: WritingWorkUpdateRequest):
    try: row=content_features.update_writing_work(work_id,body.model_dump())
    except ValueError as exc: raise HTTPException(422,"Invalid writing work update") from exc
    if not row:raise HTTPException(404,"writing work not found")
    return row

@app.delete("/api/v1/writing/works/{work_id}")
def writing_works_delete(work_id: int):
    if not content_features.delete_writing_work(work_id):raise HTTPException(404,"writing work not found")
    return {"deleted":True,"work_id":work_id}

@app.post("/api/v1/recommendations/brief")
def recommendation_brief(body: BriefRequest):
    field_errors = _nested_brief_validation_errors(body)
    if field_errors:
        logger.info("Brief nested request shape rejected fields=%s", [item["field"] for item in field_errors])
        return JSONResponse(status_code=422, content={"error_code": "BRIEF_VALIDATION_FAILED",
                            "message": "创作方案未通过校验，请按步骤提示调整。", "field_errors": field_errors})
    try:
        return content_features.create_brief(body.model_dump(exclude_unset=True))
    except LookupError as exc:
        logger.exception("Brief category lookup failed")
        field = "creation_context.unified_subcategory_id"
        return JSONResponse(status_code=422, content={"error_code": "BRIEF_VALIDATION_FAILED",
                            "message": "创作方向已不可用，请重新选择题材和统一细分类。",
                            "field_errors": [{"field": field, "code": "missing_direction",
                                              "message": _brief_validation_message(field, "missing_direction")}]})
    except PermissionError as exc:
        logger.exception("Brief creation channel is not enabled")
        field = "creation_context.channel"
        return JSONResponse(status_code=403, content={"error_code": "BRIEF_VALIDATION_FAILED",
                            "message": "当前频道暂未开放创作。",
                            "field_errors": [{"field": field, "code": "channel_unavailable",
                                              "message": _brief_validation_message(field, "channel_unavailable")}]})
    except ValueError as exc:
        logger.exception("Brief validation or current-scope authorization rejected the request")
        return JSONResponse(status_code=422, content={"error_code": "BRIEF_VALIDATION_FAILED",
                            "message": "创作方案未通过校验，请按步骤提示调整。",
                            "field_errors": _brief_business_validation(exc)})
    except sqlite3.Error as exc:
        logger.exception("Brief current-scope authorization could not read classification data")
        return JSONResponse(status_code=503, content={"error_code": "BRIEF_SERVICE_UNAVAILABLE",
                            "message": "当前无法完成素材校验，请稍后重试。",
                            "field_errors": [{"field": "service", "code": "unavailable",
                                              "message": "服务暂时无法读取授权数据，请稍后重试。"}]})

@app.post("/api/v1/recommendations/history")
def recommendation_save(body: RecommendationSaveRequest):
    try:return content_features.save_recommendation(body.channel,body.genre,body.strategy,body.filters,body.result,body.brief,body.test_mode)
    except ValueError as exc:raise HTTPException(422,str(exc))

@app.get("/api/v1/recommendations/history")
def recommendation_history(limit: int = Query(50,ge=1,le=200)):
    return {"items":content_features.list_recommendations(limit)}

@app.get("/api/v1/recommendations/history/{recommendation_id}")
def recommendation_history_detail(recommendation_id: int):
    result=content_features.get_recommendation(recommendation_id)
    if not result:raise HTTPException(404,"recommendation not found")
    return result

@app.delete("/api/v1/recommendations/history/{recommendation_id}")
def recommendation_history_delete(recommendation_id: int):
    if not content_features.delete_recommendation(recommendation_id):raise HTTPException(404,"recommendation not found")
    return {"deleted":True,"recommendation_id":recommendation_id}

@app.get("/api/v1/dashboard/phase3")
def dashboard_phase3():
    overview=descriptive.overview(); extra=content_features.dashboard_features()
    db=classification_data.connect()
    try:
      channel=[dict(r) for r in db.execute("SELECT gender,count(*) work_count FROM works GROUP BY gender")]
      descriptions=db.execute("SELECT count(*) FROM works WHERE description IS NOT NULL AND trim(description)<>''").fetchone()[0]
      latest=db.execute("SELECT max(updated_at) FROM works").fetchone()[0]
    finally:db.close()
    return {"scale":{"work_count":overview["work_count"],"rank_count":overview["rank_appearance_count"],"description_count":descriptions,"latest_update":latest,"platforms":overview["platforms"]},"market":{"channels":channel,"platforms":overview["platforms"]},"feature_library":extra["features"]|{"relation_work_count":extra["relation_work_count"]},"creation_decisions":{"strategy_counts":extra["strategy_counts"],"recent_recommendations":extra["recent_recommendations"]}}

@app.get("/api/v1/content-features/overview")
def content_features_overview(include_pending: bool = False):
    """Read persistent feature entities and relations; pending requires opt-in."""
    from collections import Counter
    db=content_features.connect()
    try:
        works=[dict(x) for x in db.execute("SELECT DISTINCT w.platform,w.platform_work_id work_id,w.title,w.original_category FROM works w JOIN feature_work_relations r USING(work_pk)").fetchall()]
        fs=[dict(x) for x in db.execute("SELECT * FROM feature_entities").fetchall()]
        rs=[dict(x) for x in db.execute("SELECT r.*,w.platform,w.platform_work_id work_id,w.title FROM feature_work_relations r JOIN works w USING(work_pk)").fetchall()]
        tags=[dict(x) for x in db.execute("SELECT t.original_tag,w.platform,w.platform_work_id work_id FROM feature_original_tags t JOIN works w USING(work_pk)").fetchall()]
    finally: db.close()
    if not include_pending:
        approved={f["feature_key"] for f in fs if f["judgment_status"]=="approved"}
        rs=[x for x in rs if x["judgment_status"]=="approved" and x["feature_key"] in approved]
    counts=Counter(f["dimension"] for f in fs)
    return {"sample_work_count":len(works),"sample_denominator":len(works),"sample_scope":"40??????????????","feature_count":len(fs),"relation_count":len(rs),"approved_count":sum(x["judgment_status"]=="approved" for x in rs),"pending_count":sum(x["judgment_status"]=="pending" for x in rs),"original_tag_count":len(tags),"include_pending":include_pending,"dimensions":[{"name":k,"label":k,"count":v} for k,v in counts.items()],"original_tags":tags,"features":[{**f,"feature_id":f["feature_key"],"feature_dimension":f["dimension"],"supporting_work_count":len({x["work_pk"] for x in rs if x["feature_key"]==f["feature_key"]}),"review_status":f["judgment_status"],"evidence":next((x["evidence_text"] for x in rs if x["feature_key"]==f["feature_key"]),""),"source":f.get("dimension","")} for f in fs if include_pending or f["judgment_status"]=="approved"],"works":works,"relations":rs}


@app.get("/api/v1/admin/standard-features/{concept_id}")
def admin_standard_feature_detail(concept_id: str):
    """Read one standard concept, its exact evidence, quality and review history."""
    db = classification_data._connect_export_readonly()
    db.execute("PRAGMA query_only=ON")
    try:
        concept = db.execute("SELECT * FROM standard_feature_concepts WHERE standard_concept_id=?", (concept_id,)).fetchone()
        if concept is None:
            raise HTTPException(404, "标准内容特征不存在。")
        relation_columns = {row[1] for row in db.execute("PRAGMA table_info(standard_feature_relations)")}
        quality = "r.auto_quality_status" if "auto_quality_status" in relation_columns else "NULL AS auto_quality_status"
        reason = "r.auto_quality_reason" if "auto_quality_reason" in relation_columns else "NULL AS auto_quality_reason"
        relations = [dict(row) for row in db.execute(f"""SELECT r.relation_id,r.work_pk,r.judgment_status,{quality},{reason},
            r.recognition_source,r.matching_method,r.recognition_version,r.dictionary_version,r.created_at,r.updated_at,
            w.title,w.platform,w.original_category FROM standard_feature_relations r
            LEFT JOIN works w ON w.work_pk=r.work_pk WHERE r.standard_concept_id=? ORDER BY r.relation_id DESC LIMIT 500""", (concept_id,))]
        evidence = [dict(row) for row in db.execute("""SELECT e.evidence_id,e.relation_id,e.work_pk,e.evidence_text,e.evidence_start,e.evidence_end,
            e.source_description_hash,e.recognition_source,e.created_at FROM standard_feature_evidence e
            WHERE e.standard_concept_id=? ORDER BY e.evidence_id DESC LIMIT 500""", (concept_id,))]
        logs = []
        if "standard_feature_review_logs" in {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
            logs = [dict(row) for row in db.execute("""SELECT l.* FROM standard_feature_review_logs l
                JOIN standard_feature_relations r USING(relation_id) WHERE r.standard_concept_id=?
                ORDER BY l.reviewed_at DESC LIMIT 500""", (concept_id,))]
        return {"concept": dict(concept), "relation_count": len(relations), "relations": relations,
                "evidence": evidence, "review_logs": logs,
                "authorization_note": "Read-only detail. Existing auto-quality and manual rejection rules remain authoritative."}
    finally:
        db.close()


@app.post("/api/v1/analysis/files/preview")
async def preview_analysis_file(file: UploadFile = File(...), sheet: str | None = Form(default=None)):
    return await file_analysis.preview_upload(file, sheet)


@app.post("/api/v1/analysis/files/run")
async def run_file_analysis(
    file: UploadFile = File(...), platform: str = Form(...), data_type: str = Form(...),
    analysis_type: str = Form("overview"), sheet: str | None = Form(default=None),
    mapping: str = Form("{}"), options: str = Form("{}"),
):
    import json
    try:
        parsed_mapping, parsed_options = json.loads(mapping), json.loads(options)
        if not isinstance(parsed_mapping, dict) or not isinstance(parsed_options, dict):
            raise ValueError("mapping 和 options 必须为 JSON 对象")
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(422, f"mapping/options 格式错误：{exc}") from exc
    return await file_analysis.analyze_upload(
        file, platform=platform, data_type=data_type, analysis_type=analysis_type,
        sheet=sheet, mapping=parsed_mapping, options=parsed_options,
    )


class AIActionRequest(BaseModel):
    payload: dict[str, Any] = Field(default_factory=dict)


@app.post("/api/v1/ai/{action}")
def run_ai_action(action: str, body: AIActionRequest):
    try:
        return ai_service.run(action, **body.payload)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


class FemaleRelationRequest(BaseModel):
    work_id: str
    platform: str
    original_category: str = ""
    original_tags: str | list[str] = ""
    description: str = ""


class FemaleRelationBatchRequest(BaseModel):
    items: list[FemaleRelationRequest] = Field(default_factory=list, max_length=100)


@app.post("/api/v1/classification/female-relation")
def classify_female_relation(body: FemaleRelationRequest):
    provider = ai_service._providers.get("classify_female_relation")
    return female_relation.classify(work_id=body.work_id, platform=body.platform,
        category=body.original_category, tags=body.original_tags, description=body.description,
        ai=provider, model_name=getattr(provider, "model_name", "not_configured"))


@app.post("/api/v1/classification/female-relation/batch")
def classify_female_relation_batch(body: FemaleRelationBatchRequest, limit: int = Query(20, ge=1, le=100)):
    provider = ai_service._providers.get("classify_female_relation")
    items = body.items[:limit]
    return {"requested": len(body.items), "processed": len(items), "ai_configured": provider is not None,
        "results": [female_relation.classify(work_id=x.work_id, platform=x.platform,
            category=x.original_category, tags=x.original_tags, description=x.description,
            ai=provider, model_name=getattr(provider, "model_name", "not_configured")) for x in items]}


@app.get("/api/v1/dashboard/summary")
def get_dashboard_summary():
    overview = descriptive.overview()
    db = classification_data.connect()
    try:
        imports = db.execute("SELECT batch_id,platform,file_name,started_at,completed_at,status,success_count,failed_count FROM import_batches ORDER BY batch_id DESC LIMIT 8").fetchall()
    finally:
        db.close()
    missing = overview.get("missing", {})
    recent_imports = [{"task_id": "import-" + str(row["batch_id"]), "task_type": "\u6587\u4ef6\u5bfc\u5165",
                       "status": row["status"], "started_at": row["started_at"],
                       "completed_at": row["completed_at"], "success_count": row["success_count"],
                       "failed_count": row["failed_count"], "file_name": row["file_name"]}
                      for row in imports]
    return {"work_count": overview["work_count"], "rank_observation_count": overview["rank_appearance_count"],
            "quality_issue_count": sum(int(value) for value in missing.values()), "latest_task": recent_imports[0] if recent_imports else None,
            "rank_monitor": {}, "recent_tasks": recent_imports, "platforms": overview["platforms"]}


def _legacy_disabled():
    raise HTTPException(410, detail="\u8be5\u5728\u7ebf\u91c7\u96c6\u4e0e\u4efb\u52a1\u63a5\u53e3\u5df2\u505c\u7528\u3002\u8bf7\u5bfc\u51fa CSV/Excel\uff0c\u6838\u9a8c\u540e\u7531\u7528\u6237\u786e\u8ba4\u5bfc\u5165 SQLite\u3002")


@app.get("/api/v1/rank-targets")
def get_rank_targets(*_args, **_kwargs):
    _legacy_disabled()


@app.get("/api/v1/rank-targets/{rank_definition_id}/history")
def get_rank_target_history(rank_definition_id: int):
    _legacy_disabled()


@app.get("/api/v1/tasks/recent")
def get_recent_tasks(limit: int = Query(12, ge=1, le=100)):
    _legacy_disabled()


@app.post("/api/v1/update-checks", status_code=202)
def post_update_check():
    _legacy_disabled()


@app.post("/api/v1/crawl-tasks", status_code=202)
def post_crawl_task():
    _legacy_disabled()


@app.get("/api/v1/update-checks/{check_id}")
def get_update_check(check_id: str):
    _legacy_disabled()


@app.get("/api/v1/update-plans/{plan_id}")
def get_update_plan(plan_id: str):
    _legacy_disabled()


@app.post("/api/v1/update-plans/{plan_id}/cancel")
def post_cancel_update_plan(plan_id: str):
    _legacy_disabled()


@app.post("/api/v1/update-plans/{plan_id}/execute", status_code=202)
def post_execute_plan(plan_id: str, body: ConfirmUpdateRequest = ConfirmUpdateRequest(), idempotency_key: str | None = None):
    if not body.confirmed: raise HTTPException(400, "confirmation required")
    return workflow.execute_plan(plan_id, idempotency_key)


@app.get("/api/v1/tasks")
def get_tasks(status: str | None = None, task_type: str | None = None,
              page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)):
    _legacy_disabled()


@app.get("/api/v1/tasks/{task_id}")
def get_task(task_id: str):
    _legacy_disabled()


@app.get("/api/v1/tasks/{task_id}/logs")
def get_task_logs(task_id: str, after: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=1000)):
    _legacy_disabled()


@app.post("/api/v1/tasks/{task_id}/cancel")
def post_cancel_task(task_id: str):
    _legacy_disabled()


@app.post("/api/v1/tasks/{task_id}/retry", status_code=202)
def post_retry_task(task_id: str):
    _legacy_disabled()


@app.get("/api/v1/works")
def get_works(q: str | None = None, author: str | None = None, platform_code: str | None = None,
              tag: str | None = None, serial_status: str | None = None, quality: str | None = None,
              collected_from: date | None = None, collected_to: date | None = None,
              page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
              sort: str = "last_seen_at_utc", order: str = "desc"):
    if quality not in (None, "issues", "clean", "complete", "partial", "pending_review", "unknown"):
        raise HTTPException(422, detail="SQLite \u4e0d\u652f\u6301\u8be5\u6570\u636e\u8d28\u91cf\u6761\u4ef6")
    if serial_status:
        # This field is present in normalized import rows, not on the canonical work row.
        pass
    db = classification_data.connect()
    try:
        clauses, params = [], []
        if q:
            clauses.append("(w.title LIKE ? OR w.platform_work_id LIKE ?)")
            params.extend(["%" + q + "%", "%" + q + "%"])
        if author:
            clauses.append("w.author LIKE ?"); params.append("%" + author + "%")
        if platform_code:
            clauses.append("w.platform=?"); params.append(platform_code)
        if tag:
            clauses.append("w.original_tags LIKE ?"); params.append("%" + tag + "%")
        if serial_status:
            clauses.append("""EXISTS (SELECT 1 FROM appearances a
                WHERE a.platform=w.platform AND json_extract(a.normalized_json,'$.work_id')=w.platform_work_id
                  AND json_extract(a.normalized_json,'$.serial_status')=?)""")
            params.append(serial_status)
        required_missing = "(w.title IS NULL OR trim(w.title)='' OR w.author IS NULL OR trim(w.author)='' OR w.description IS NULL OR trim(w.description)='' OR w.word_count IS NULL OR trim(w.word_count)='')"
        if quality in ("issues", "partial"):
            clauses.append(required_missing)
        elif quality in ("clean", "complete"):
            clauses.append("NOT " + required_missing)
        elif quality in ("pending_review", "unknown"):
            clauses.append("1=0")
        if collected_from:
            clauses.append("EXISTS(SELECT 1 FROM rank_appearances r WHERE r.work_pk=w.work_pk AND r.captured_at>=?)")
            params.append(str(collected_from))
        if collected_to:
            clauses.append("EXISTS(SELECT 1 FROM rank_appearances r WHERE r.work_pk=w.work_pk AND r.captured_at<=?)")
            params.append(str(collected_to) + " 23:59:59")
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        total = int(db.execute("SELECT count(*) FROM works w" + where, params).fetchone()[0])
        order_sql = "w.updated_at DESC" if order.lower() != "asc" else "w.updated_at ASC"
        rows = db.execute("SELECT w.* FROM works w" + where + " ORDER BY " + order_sql + " LIMIT ? OFFSET ?",
                          params + [page_size, (page-1)*page_size]).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item.update(source_work_id=item.get("platform_work_id"), platform_name={"fanqie":"\u756a\u8304","qidian":"\u8d77\u70b9","qimao":"\u4e03\u732b","jjwxc":"\u664b\u6c5f"}.get(item.get("platform"), item.get("platform")),
                        last_seen_at_utc=item.get("updated_at"), serial_status=None,
                        quality_status=("partial" if any(not str(item.get(k) or "").strip() for k in ("title","author","description","word_count")) else "complete"), tags=[])
            item["tags"] = [token for token in __import__("re").split(r"[,;|\s\uFF0C\u3001\uFF1B]+", item.get("original_tags") or "") if token]
            items.append(item)
        return {"items": items, "total": total, "page": page, "page_size": page_size}
    finally:
        db.close()


@app.get("/api/v1/works/{work_id}")
def get_work(work_id: int):
    db = classification_data.connect()
    try:
        row = db.execute("SELECT * FROM works WHERE work_pk=?", (work_id,)).fetchone()
        if not row:
            raise HTTPException(404, detail="\u4f5c\u54c1\u4e0d\u5b58\u5728")
        item = dict(row)
        latest = db.execute("SELECT a.normalized_json,a.classification_json,i.imported_at FROM appearances a LEFT JOIN imports i USING(import_id) WHERE a.platform=? AND json_extract(a.normalized_json,'$.work_id')=? ORDER BY a.appearance_id DESC LIMIT 1", (item.get("platform"), str(item.get("platform_work_id")))).fetchone()
        normalized = json.loads(latest["normalized_json"] or "{}") if latest else {}
        classification = json.loads(latest["classification_json"] or "{}") if latest else {}
        raw_tags = descriptive._original_tags(item.get("original_tags"))
        item.update(source_work_id=item.get("platform_work_id"), platform_name={"fanqie":"\u756a\u8304","qidian":"\u8d77\u70b9","qimao":"\u4e03\u732b","jjwxc":"\u664b\u6c5f"}.get(item.get("platform"), item.get("platform")),
                    last_seen_at_utc=(normalized.get("collected_at") or normalized.get("collected_at_utc") or (latest["imported_at"] if latest else None) or item.get("updated_at")),
                    serial_status=normalized.get("serial_status"), quality_status=("partial" if any(not str(item.get(k) or "").strip() for k in ("title","author","description")) else "complete"),
                    description=item.get("description"), word_count=item.get("word_count") or normalized.get("word_count"),
                    original_category=item.get("original_category") or normalized.get("original_category"),
                    channel=item.get("gender"), unified_genre=classification.get("unified_category_l1") or classification.get("unified_category_l2"),
                    tags=[{"raw_label": token} for token in raw_tags])
        return item
    finally:
        db.close()


@app.get("/api/v1/works/{work_id}/snapshots")
def get_work_snapshots(work_id: int, limit: int = Query(100, ge=1, le=500)):
    db = classification_data.connect()
    try:
        rows = db.execute("SELECT captured_at,rank_position,board_name,board_type,board_period FROM rank_appearances WHERE work_pk=? ORDER BY captured_at DESC LIMIT ?", (work_id,limit)).fetchall()
        return {"items": [dict(r, captured_at_utc=r["captured_at"]) for r in rows]}
    finally:
        db.close()


@app.get("/api/v1/works/{work_id}/metrics")
def get_work_metrics(work_id: int, limit: int = Query(300, ge=1, le=1000)):
    return {"items": []}


@app.get("/api/v1/works/{work_id}/rankings")
def get_work_rankings(work_id: int, limit: int = Query(300, ge=1, le=1000)):
    db = classification_data.connect()
    try:
        rows = db.execute("SELECT board_name,board_type,board_period,rank_position,captured_at,source_sheet,source_row FROM rank_appearances WHERE work_pk=? ORDER BY captured_at DESC LIMIT ?", (work_id,limit)).fetchall()
        return {"items": [dict(r, rank_position=r["rank_position"], captured_at_utc=r["captured_at"], source_period_text=r["board_period"]) for r in rows]}
    finally:
        db.close()


@app.get("/api/v1/works/{work_id}/crawl-records")
def get_work_crawl_records(work_id: int, limit: int = Query(200, ge=1, le=500)):
    db = classification_data.connect()
    try:
        rows = db.execute("SELECT import_id,source_sheet,source_row,captured_at FROM rank_appearances WHERE work_pk=? ORDER BY captured_at DESC LIMIT ?", (work_id,limit)).fetchall()
        return {"items": [dict(r, crawl_task_id=None, record_status="imported", recorded_at_utc=r["captured_at"]) for r in rows]}
    finally:
        db.close()

app.include_router(female_relations_api.router)
app.include_router(platforms_api.router)

