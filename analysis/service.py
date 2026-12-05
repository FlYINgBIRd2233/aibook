"""File-backed analysis orchestration; algorithms can be registered independently."""
from __future__ import annotations

from typing import Any, Callable, Iterable

from analysis.contracts import AnalysisRecord


Analyzer = Callable[..., dict[str, Any]]


class AnalysisService:
    def __init__(self) -> None:
        self._analyzers: dict[str, Analyzer] = {}

    def register(self, analysis_type: str, function: Analyzer) -> None:
        self._analyzers[analysis_type] = function

    def run_analysis(
        self,
        *,
        records: Iterable[AnalysisRecord],
        platform: str,
        data_type: str,
        analysis_type: str,
        options: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        rows = tuple(records)
        analyzer = self._analyzers.get(analysis_type)
        if analyzer is None:
            return {
                "status": "not_implemented",
                "analysis_type": analysis_type,
                "message": "分析函数尚未注册；上传和数据合同已就绪。",
                "record_count": len(rows),
                "statistics": {},
            }
        return {
            "status": "complete",
            "analysis_type": analysis_type,
            "record_count": len(rows),
            "statistics": analyzer(records=rows, platform=platform, data_type=data_type, options=options or {}),
        }


analysis_service = AnalysisService()
