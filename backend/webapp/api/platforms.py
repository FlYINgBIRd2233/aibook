from __future__ import annotations

from fastapi import APIRouter

from analysis import descriptive

router = APIRouter()


@router.get("/api/v1/platforms")
def get_platforms():
    names = {"fanqie": "番茄", "qidian": "起点", "qimao": "七猫", "jjwxc": "晋江"}
    overview = descriptive.overview()
    counts = {item["platform_code"]: item["work_count"] for item in overview["platforms"]}
    return {"items": [
        {"platform_code": code, "platform_name": name, "base_url": "", "integration_status": "file_import",
         "status_reason": "独立爬虫导出 CSV/Excel 后由用户确认导入", "work_count": counts.get(code, 0), "rank_definitions": []}
        for code, name in names.items()
    ]}
