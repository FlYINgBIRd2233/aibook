from __future__ import annotations

import csv
import io
import json

from fastapi import APIRouter, Query
from fastapi.responses import Response

from analysis import descriptive

router = APIRouter()


@router.get("/api/v1/analysis/overview/compact")
def descriptive_overview_compact(platform: str | None = None, gender: str | None = None, category_l1: str | None = None, category_l2: str | None = None, board_type: str | None = None, captured_from: str | None = None, captured_to: str | None = None):
    ov=descriptive.overview(); gen=descriptive.genres(platform=platform,gender=gender,category_l1=category_l1,category_l2=category_l2,board_type=board_type,captured_from=captured_from,captured_to=captured_to); wb=descriptive.workbench(platform=platform,gender=gender,category_l1=category_l1,category_l2=category_l2,board_type=board_type,captured_from=captured_from,captured_to=captured_to)
    total=gen["sample_count"]
    return {"sample_count":total,"rank_count":wb["rank_appearance_count"],"platform_count":sum(x["work_count"]>0 for x in gen["platform_distribution"]),"platforms":gen["platform_distribution"],"gender":gen["gender_distribution"],"category_l1":gen["category_l1"][:15],"category_l2":gen["category_l2"][:15],"word_count":wb["word_count_distribution"],"serial_status":wb["serial_status_distribution"],"latest_capture_date":ov.get("latest_capture_date"),"quality":ov.get("missing",{}),"quality_denominator":ov.get("work_count",0),"sample_scope":gen.get("classification_source_note")}


@router.get("/api/v1/analysis/overview")
def descriptive_overview():
    return descriptive.overview()


@router.get("/api/v1/analysis/workbench")
def descriptive_workbench(platform: str | None = None, gender: str | None = None,
                          category_l1: str | None = None, category_l2: str | None = None,
                          relation_type: str | None = None, board_name: str | None = None,
                          board_type: str | None = None, board_period: str | None = None,
                          captured_from: str | None = None, captured_to: str | None = None,
                          classification_status: str | None = None):
    return descriptive.workbench(platform=platform, gender=gender, category_l1=category_l1,
        category_l2=category_l2, relation_type=relation_type, board_name=board_name,
        board_type=board_type, board_period=board_period, captured_from=captured_from,
        captured_to=captured_to, classification_status=classification_status)


@router.get("/api/v1/analysis/genres")
def descriptive_genres(platform: str | None = None, gender: str | None = None,
                       category_l1: str | None = None, category_l2: str | None = None,
                       relation_type: str | None = None, board_name: str | None = None,
                       board_type: str | None = None, board_period: str | None = None,
                       captured_from: str | None = None, captured_to: str | None = None,
                       classification_status: str | None = None):
    return descriptive.genres(platform=platform, gender=gender,
                              category_l1=category_l1, category_l2=category_l2, relation_type=relation_type,
                              board_name=board_name, board_type=board_type, board_period=board_period,
                              captured_from=captured_from, captured_to=captured_to, classification_status=classification_status)


@router.get("/api/v1/analysis/genre-performance")
def descriptive_genre_performance(platform: str | None = None, gender: str | None = None,
                                  category_l1: str | None = None, category_l2: str | None = None,
                                  relation_type: str | None = None, board_name: str | None = None,
                                  board_type: str | None = None, board_period: str | None = None,
                                  captured_from: str | None = None, captured_to: str | None = None,
                                  classification_status: str | None = None):
    return descriptive.genre_performance(platform=platform, gender=gender,
        category_l1=category_l1, category_l2=category_l2, relation_type=relation_type,
        board_name=board_name, board_type=board_type, board_period=board_period,
        captured_from=captured_from, captured_to=captured_to, classification_status=classification_status)


@router.get("/api/v1/analysis/tags")
def descriptive_tags(platform: str | None = None, gender: str | None = None,
                     category_l1: str | None = None, category_l2: str | None = None,
                     relation_type: str | None = None,
                     board_name: str | None = None, board_type: str | None = None, board_period: str | None = None,
                     captured_from: str | None = None, captured_to: str | None = None,
                     classification_status: str | None = None,
                       limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), q: str | None = None,
                       sort: str = "frequency"):
    return descriptive.tags(platform=platform, gender=gender,
                            category_l1=category_l1, category_l2=category_l2, relation_type=relation_type, limit=limit,
                            board_name=board_name, board_type=board_type, board_period=board_period,
                            captured_from=captured_from, captured_to=captured_to, classification_status=classification_status, offset=offset, q=q, sort=sort)


@router.get("/api/v1/analysis/tag-combinations")
def descriptive_tag_combinations(platform: str | None = None, gender: str | None = None,
                                 category_l1: str | None = None, category_l2: str | None = None,
                                 relation_type: str | None = None,
                                 board_name: str | None = None, board_type: str | None = None, board_period: str | None = None,
                                 captured_from: str | None = None, captured_to: str | None = None,
                                 classification_status: str | None = None, limit: int = Query(50, ge=1, le=200)):
    return descriptive.tag_combinations(platform=platform, gender=gender, category_l1=category_l1,
        category_l2=category_l2, relation_type=relation_type, limit=limit, board_name=board_name,
        board_type=board_type, board_period=board_period, captured_from=captured_from,
        captured_to=captured_to, classification_status=classification_status)


@router.get("/api/v1/analysis/tag-trends")
def descriptive_tag_trends(platform: str | None = None, gender: str | None = None,
                           category_l1: str | None = None, category_l2: str | None = None,
                           relation_type: str | None = None, limit: int = Query(20, ge=1, le=100)):
    return descriptive.tag_trends(platform=platform, gender=gender, category_l1=category_l1,
                                  category_l2=category_l2, relation_type=relation_type, limit=limit)


@router.get("/api/v1/analysis/representative-works")
def descriptive_representative_works(dimension: str | None = None, topic: str | None = None,
                                    tag: str | None = None, tag_a: str | None = None, tag_b: str | None = None,
                                    platform: str | None = None, gender: str | None = None,
                                    category_l1: str | None = None, category_l2: str | None = None,
                                    relation_type: str | None = None, board_name: str | None = None,
                                    board_type: str | None = None, board_period: str | None = None,
                                    captured_from: str | None = None, captured_to: str | None = None,
                                    classification_status: str | None = None,
                                    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    return descriptive.representative_works(dimension=dimension, topic=topic, tag=tag, tag_a=tag_a, tag_b=tag_b,
        platform=platform, gender=gender, category_l1=category_l1, category_l2=category_l2, relation_type=relation_type,
        board_name=board_name, board_type=board_type, board_period=board_period, captured_from=captured_from,
        captured_to=captured_to, classification_status=classification_status, page=page, page_size=page_size)


@router.get("/api/v1/analysis/representative-works/export.csv")
def export_descriptive_representative_works(dimension: str | None = None, topic: str | None = None,
                                            tag: str | None = None, tag_a: str | None = None, tag_b: str | None = None,
                                            platform: str | None = None, gender: str | None = None,
                                            category_l1: str | None = None, category_l2: str | None = None,
                                            relation_type: str | None = None, board_name: str | None = None,
                                            board_type: str | None = None, board_period: str | None = None,
                                            captured_from: str | None = None, captured_to: str | None = None,
                                            classification_status: str | None = None):
    opts=dict(dimension=dimension,topic=topic,tag=tag,tag_a=tag_a,tag_b=tag_b,platform=platform,gender=gender,
        category_l1=category_l1,category_l2=category_l2,relation_type=relation_type,board_name=board_name,
        board_type=board_type,board_period=board_period,captured_from=captured_from,captured_to=captured_to,
        classification_status=classification_status)
    first=descriptive.representative_works(**opts,page=1,page_size=100);items=list(first["items"])
    for page in range(2,first["page_count"]+1):items.extend(descriptive.representative_works(**opts,page=page,page_size=100)["items"])
    out=io.StringIO(newline="");writer=csv.writer(out);writer.writerow(["platform","platform_work_id","title","author","channel","dimension","topic","original_category","original_tags","description","rank_appearances_json","unverified_rank_appearances_json"])
    for item in items:writer.writerow([item["platform"],item["platform_work_id"],item["title"],item["author"],item["channel"],item["dimension"],item["topic"],item["original_category"],item["original_tags"],item["description"],json.dumps(item["rank_appearances"],ensure_ascii=False),json.dumps(item["unverified_rank_appearances"],ensure_ascii=False)])
    return Response(content="\ufeff"+out.getvalue(),media_type="text/csv; charset=utf-8",headers={"Content-Disposition":"attachment; filename=novelscope_representative_works.csv"})


@router.get("/api/v1/analysis/popular")
def descriptive_popular(platform: str | None = None, gender: str | None = None,
                        category_l1: str | None = None, category_l2: str | None = None,
                        relation_type: str | None = None, board_name: str | None = None,
                        board_type: str | None = None, board_period: str | None = None,
                        captured_from: str | None = None, captured_to: str | None = None,
                        classification_status: str | None = None,
                        limit: int = Query(50, ge=1, le=100)):
    return descriptive.popular(platform=platform, gender=gender, category_l1=category_l1,
        category_l2=category_l2, relation_type=relation_type, limit=limit, board_name=board_name,
        board_type=board_type, board_period=board_period, captured_from=captured_from,
        captured_to=captured_to, classification_status=classification_status)


@router.get("/api/v1/analysis/compare")
def descriptive_compare(gender: str | None = None, category_l1: str | None = None,
                        category_l2: str | None = None, relation_type: str | None = None,
                        board_name: str | None = None, board_type: str | None = None,
                        board_period: str | None = None, captured_from: str | None = None,
                        captured_to: str | None = None, classification_status: str | None = None):
    return descriptive.compare_platforms(gender=gender, category_l1=category_l1,
        category_l2=category_l2, relation_type=relation_type, board_name=board_name,
        board_type=board_type, board_period=board_period, captured_from=captured_from,
        captured_to=captured_to, classification_status=classification_status)


@router.get("/api/v1/analysis/trends")
def descriptive_trends(platform: str | None = None, gender: str | None = None,
                       category_l1: str | None = None, category_l2: str | None = None,
                       relation_type: str | None = None, board_name: str | None = None,
                       board_type: str | None = None, board_period: str | None = None,
                       captured_from: str | None = None, captured_to: str | None = None,
                       classification_status: str | None = None):
    return descriptive.trends(platform=platform, gender=gender, category_l1=category_l1,
        category_l2=category_l2, relation_type=relation_type, board_name=board_name,
        board_type=board_type, board_period=board_period, captured_from=captured_from,
        captured_to=captured_to, classification_status=classification_status)
