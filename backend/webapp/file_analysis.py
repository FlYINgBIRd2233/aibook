"""Temporary file parsing and conversion into the analysis contract."""
from __future__ import annotations

import csv
import io
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import HTTPException, UploadFile

from analysis.adapters import file_mapping_to_analysis
from analysis.contracts import AnalysisSource
from analysis.quality import analyze_quality

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_PREVIEW_ROWS = 20
MAX_ANALYSIS_ROWS = 100_000


def _workbook(content: bytes, filename: str):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise HTTPException(503, "Excel 支持需要安装 openpyxl") from exc
    try:
        return load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:
        raise HTTPException(400, f"无法读取 Excel 文件：{exc}") from exc


async def read_upload(file: UploadFile, sheet: str | None = None) -> tuple[list[str], list[list[Any]], str, list[str]]:
    filename = Path(file.filename or "upload.csv").name
    content = await file.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(413, "文件不能超过 20 MB")
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("gb18030")
        rows = csv.reader(io.StringIO(text))
        all_rows = list(rows)
        headers = [str(value).strip() for value in (all_rows[0] if all_rows else [])]
        return headers, all_rows[1:MAX_ANALYSIS_ROWS + 1], "", []
    if suffix in {".xlsx", ".xlsm"}:
        book = _workbook(content, filename)
        sheets = book.sheetnames
        if not sheets:
            raise HTTPException(400, "工作簿没有工作表")
        if sheet and sheet not in sheets:
            raise HTTPException(422, f"工作表不存在，可选：{', '.join(sheets)}")
        worksheet = book[sheet or sheets[0]]
        iterator = worksheet.iter_rows(values_only=True)
        first = next(iterator, ())
        headers = [str(value).strip() if value is not None else "" for value in first]
        data = [list(row) for _, row in zip(range(MAX_ANALYSIS_ROWS + 1), iterator)]
        book.close()
        return headers, data, worksheet.title, sheets
    raise HTTPException(415, "仅支持 CSV、XLSX 和 XLSM 文件")


def _json_value(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


async def preview_upload(file: UploadFile, sheet: str | None = None) -> dict[str, Any]:
    headers, rows, selected_sheet, sheets = await read_upload(file, sheet)
    return {
        "filename": Path(file.filename or "upload.csv").name,
        "sheet": selected_sheet,
        "sheets": sheets,
        "columns": headers,
        "preview": [[_json_value(value) for value in row[:len(headers)]] for row in rows[:MAX_PREVIEW_ROWS]],
        "row_count": len(rows),
        "truncated": len(rows) >= MAX_ANALYSIS_ROWS,
    }


async def analyze_upload(file: UploadFile, *, platform: str, data_type: str, analysis_type: str,
                         sheet: str | None = None, mapping: dict[str, str] | None = None,
                         options: dict[str, Any] | None = None) -> dict[str, Any]:
    if not platform.strip() or not data_type.strip():
        raise HTTPException(422, "platform 和 data_type 必填")
    headers, rows, selected_sheet, _ = await read_upload(file, sheet)
    lookup = {header.casefold(): index for index, header in enumerate(headers)}
    fields = {key: value for key, value in (mapping or {}).items() if value}
    absent = [column for column in fields.values() if column.casefold() not in lookup]
    if absent:
        raise HTTPException(422, f"映射列不存在：{', '.join(absent)}")
    source_kind = "csv" if Path(file.filename or "").suffix.lower() == ".csv" else "excel"
    records = []
    for index, row in enumerate(rows, start=2):
        item: dict[str, Any] = {"platform": platform, "source_metadata": {"data_type": data_type}}
        for target, column in fields.items():
            position = lookup[column.casefold()]
            value = row[position] if position < len(row) else None
            if target == "raw_tags":
                item[target] = [x.strip() for x in str(value or "").replace("，", ",").split(",") if x.strip()]
            elif target == "rank_position" and value not in (None, ""):
                try:
                    item[target] = int(value)
                except (TypeError, ValueError):
                    item["validation_issues"] = [f"row {index}: rank_position is not an integer"]
            elif target == "word_count_value" and value not in (None, ""):
                item[target] = value
            else:
                item[target] = None if value is None else str(value)
        source = AnalysisSource(source_kind, Path(file.filename or "upload").name, selected_sheet or None, index)
        try:
            records.append(analyze_quality(file_mapping_to_analysis(item, source=source)))
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, f"第 {index} 行无法转换：{exc}") from exc
    from analysis.service import analysis_service
    result = analysis_service.run_analysis(records=records, platform=platform, data_type=data_type,
                                           analysis_type=analysis_type, options=options)
    result.update({"filename": Path(file.filename or "upload").name, "sheet": selected_sheet,
                   "source_kind": source_kind, "persisted": False, "persistence_target": None,
                   "quality": {"complete": sum(r.record_status == "success" for r in records),
                               "partial": sum(r.record_status == "partial" for r in records),
                               "invalid": sum(r.record_status == "invalid" for r in records)}})
    return result
