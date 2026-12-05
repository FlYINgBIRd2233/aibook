"""Read-only descriptive analytics for the curated male-fiction sample."""
from __future__ import annotations

import argparse
import csv
import itertools
import json
import re
import sqlite3
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from novelscope_paths import PROJECT_ROOT

ROOT = PROJECT_ROOT
DB = ROOT / "data" / "classification.sqlite3"
OUT = ROOT / "reports" / "male_analytics_mvp"
PLATFORM_NAMES = {"fanqie": "番茄", "qidian": "起点", "qimao": "七猫", "jjwxc": "晋江"}
STATUS_TAGS = {"连载", "连载中", "已完结", "完结", "签约作品", "签约", "VIP", "签约中", "已签约", "未签约", "已签约作品", "作品签约", "免费", "免费作品"}
SMALL_SAMPLE_N = 5


def load_db():
    conn = sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    return conn


def json_obj(value):
    try:
        parsed = json.loads(value or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def parse_tags(value):
    if not value:
        return []
    try:
        parsed = json.loads(value)
        if isinstance(parsed, list):
            return list(dict.fromkeys(str(x).strip() for x in parsed if str(x).strip()))
    except (TypeError, ValueError):
        pass
    return list(dict.fromkeys(x.strip() for x in re.split(r"[,，、;；|\s]+", str(value)) if x.strip()))


def write_csv(filename, fields, rows):
    with (OUT / filename).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def quantile(values, q):
    """Inclusive linear interpolation quantile, matching numpy's default."""
    if not values:
        return None
    ordered=sorted(values)
    pos=(len(ordered)-1)*q
    lo=int(pos); hi=min(lo+1,len(ordered)-1); frac=pos-lo
    return ordered[lo]*(1-frac)+ordered[hi]*frac


def summarize_market(works, appearances):
    totals=Counter(w["platform"] for w in works)
    grouped=defaultdict(lambda:{"ids":set(),"appearance_count":0,"appearance_ids":set(),"raw":Counter()})
    for w in works:
        k=(w["platform"],w.get("category") or "???")
        grouped[k]["ids"].add(w["work_pk"]); grouped[k]["raw"][w.get("original_category") or "???"]+=1
    for a in appearances:
        k=(a["platform"],a.get("category") or "???")
        grouped[k]["appearance_count"]+=1; grouped[k]["appearance_ids"].add(a["work_pk"])
    return [{"platform":p,"category":cat,"work_count":len(v["ids"]),"platform_denominator":totals[p],
             "share":len(v["ids"])/totals[p] if totals[p] else 0,"appearance_count":v["appearance_count"],
             "appearance_works":len(v["appearance_ids"]),"raw_categories":dict(v["raw"])}
            for (p,cat),v in sorted(grouped.items())]


def summarize_ranks(rows):
    ranks=[float(r["rank_position"]) for r in rows if r.get("rank_position") not in (None,"")]
    return {"appearance_count":len(rows),"unique_works":len({r["work_pk"] for r in rows}),
            "rank_count":len(ranks),"median":statistics.median(ranks) if ranks else None,
            "p25":quantile(ranks,.25),"p75":quantile(ranks,.75)}


def summarize_tags(works):
    per_work={w["work_pk"]:set(parse_tags(w.get("original_tags"))) for w in works}
    counts=Counter(t for tags in per_work.values() for t in tags)
    pairs=Counter(pair for tags in per_work.values() for pair in itertools.combinations(sorted(tags),2))
    return per_work,counts,pairs


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    c = load_db()
    male = "".join(map(chr, (0x7537,0x9891)))
    works = [dict(r) for r in c.execute("SELECT * FROM works WHERE gender=? ORDER BY platform,platform_work_id", (male,))]
    # Resolve the latest captured classification using explicit work identity from normalized source JSON.
    category_by_work = {}
    # Use explicit source identity, never (import_id, source_row): row numbers can
    # repeat across multi-sheet imports and otherwise attach the wrong category.
    # Each work's own latest classification evidence comes from the source import record.
    for r in c.execute("SELECT work_pk,platform,platform_work_id FROM works WHERE gender=?", (male,)):
        candidates=c.execute("SELECT classification_json,normalized_json FROM appearances WHERE platform=? ORDER BY appearance_id DESC", (r["platform"],)).fetchall()
        for candidate in candidates:
            normalized=json_obj(candidate["normalized_json"])
            source_id=normalized.get("work_id") or normalized.get("platform_work_id") or normalized.get("book_id") or normalized.get("id")
            if str(source_id or "") == str(r["platform_work_id"]):
                cat=json_obj(candidate["classification_json"]).get("unified_category_l1")
                if cat:
                    category_by_work[r["work_pk"]]=cat; break
    for w in works:
        w["category"] = category_by_work.get(w["work_pk"], "未分类")
    appearances = [dict(r) for r in c.execute("""SELECT ra.*,w.work_pk,w.platform,w.platform_work_id,w.original_category,w.original_tags
        FROM rank_appearances ra JOIN works w USING(work_pk) WHERE w.gender=? ORDER BY ra.rank_appearance_id""", (male,))]
    # Classification is keyed from rank-row source; distinct original categories are retained separately.
    for a in appearances:
        a["category"] = category_by_work.get(a["work_pk"], "未分类")
        try: a["rank_num"] = float(a["rank_position"])
        except (ValueError, TypeError): a["rank_num"] = None

    # Platform denominator includes works with no rank appearance; category shares within each platform.
    platform_total = Counter(w["platform"] for w in works)
    market=summarize_market(works,appearances)
    mr=[{"platform":r["platform"],"platform_name":PLATFORM_NAMES.get(r["platform"],r["platform"]),"unified_category_l1":r["category"],
         "独立作品数":r["work_count"],"平台作品分母":r["platform_denominator"],"独立作品占比":r["share"],
         "榜单出现次数":r["appearance_count"],"榜单覆盖作品数":r["appearance_works"],
         "原始分类分布":json.dumps(r["raw_categories"],ensure_ascii=False)} for r in market]
    market_fields=list(mr[0]) if mr else ["platform","platform_name","unified_category_l1","独立作品数","平台作品分母","独立作品占比","榜单出现次数","榜单覆盖作品数","原始分类分布"]
    write_csv("market_distribution.csv",market_fields,mr)
    # Wide comparison: one category per row, explicit platform denominators and counts.
    cats=sorted({w["category"] for w in works}); comp=[]
    for cat in cats:
        row={"unified_category_l1":cat}
        for p in sorted(PLATFORM_NAMES):
            n=sum(1 for w in works if w["platform"]==p and w["category"]==cat)
            row[f"{p}_works"]=n; row[f"{p}_denominator"]=platform_total[p]; row[f"{p}_share"]=n/platform_total[p] if platform_total[p] else ""
        comp.append(row)
    write_csv("platform_category_comparison.csv",["unified_category_l1"]+[f"{p}_{x}" for p in sorted(PLATFORM_NAMES) for x in ("works","denominator","share")],comp)

    groups=defaultdict(list)
    for a in appearances: groups[(a["platform"],a["board_name"] or "未提供",a["board_type"] or "未提供",a["board_period"] or "未提供",a["category"])].append(a)
    rr=[]
    for (p,b,bt,bp,cat),rows in sorted(groups.items()):
        ranks=[a["rank_num"] for a in rows if a["rank_num"] is not None]; n=len(rows)
        rr.append({"platform":p,"platform_name":PLATFORM_NAMES.get(p,p),"board_name":b,"board_type":bt,"board_period":bp,
            "unified_category_l1":cat,"榜单出现次数":n,"上榜独立作品数":len({a["work_pk"] for a in rows}),
            "排名有效样本数":len(ranks),"排名均值":statistics.mean(ranks) if ranks else "",
            "排名中位数":statistics.median(ranks) if ranks else "","排名P25":quantile(ranks,.25) if ranks else "",
            "排名P75":quantile(ranks,.75) if ranks else "","最佳排名":min(ranks) if ranks else "","最差排名":max(ranks) if ranks else "",
            "样本提示":"样本不足（少于5次出现）" if n<SMALL_SAMPLE_N else ""})
    write_csv("ranking_performance.csv",list(rr[0]) if rr else ["platform","board_name","board_type","board_period","unified_category_l1"],rr)

    # Tags are counted once per unique work, retaining source spelling.
    per_work, tag_counts, pairs = summarize_tags(works)
    tag_works=defaultdict(set); tag_platform=defaultdict(Counter); tag_category=defaultdict(Counter); tag_status=defaultdict(Counter)
    for w in works:
        tags=per_work[w["work_pk"]]
        for t in set(tags):
            tag_works[t].add(w["work_pk"]); tag_platform[t][w["platform"]]+=1; tag_category[t][w["category"]]+=1
            tag_status[t]["状态标签" if t in STATUS_TAGS else "内容/未分类标签"]+=1
    tr=[]
    for t,ids in sorted(tag_works.items(),key=lambda kv:(-len(kv[1]),kv[0])):
        plats=Counter(next(w["platform"] for w in works if w["work_pk"]==i) for i in ids)
        tr.append({"原始标签":t,"作品数":len(ids),"全样本作品分母":len(works),"作品覆盖率":len(ids)/len(works) if works else "",
            "标签性质":"状态标签" if t in STATUS_TAGS else "内容/未分类标签",
            "状态标签提示":"不得直接作为创作卖点" if t in STATUS_TAGS else "",
            "平台分布":json.dumps({PLATFORM_NAMES.get(p,p):v for p,v in tag_platform[t].items()},ensure_ascii=False),
            "题材分布":json.dumps(tag_category[t],ensure_ascii=False)})
    write_csv("original_tag_frequency.csv",["原始标签","作品数","全样本作品分母","作品覆盖率","标签性质","状态标签提示","平台分布","题材分布"],tr)
    platform_pairs=Counter(); category_pairs=Counter()
    for w in works:
        tags=sorted(per_work[w["work_pk"]]);
        for x,y in itertools.combinations(tags,2): platform_pairs[(x,y,w["platform"])]+=1; category_pairs[(x,y,w["category"])]+=1
    tc=[]
    for (x,y),n in sorted(pairs.items(),key=lambda kv:(-kv[1],kv[0])):
        tc.append({"tag_a":x,"tag_b":y,"共现作品数":n,"全样本作品分母":len(works),"支持度":n/len(works) if works else "",
            "平台分布":json.dumps({PLATFORM_NAMES.get(p,p):v for (a,b,p),v in platform_pairs.items() if (a,b)==(x,y)},ensure_ascii=False),
            "题材分布":json.dumps({cat:v for (a,b,cat),v in category_pairs.items() if (a,b)==(x,y)},ensure_ascii=False)})
    write_csv("tag_cooccurrence.csv",["tag_a","tag_b","共现作品数","全样本作品分母","支持度","平台分布","题材分布"],tc)
    # Dense matrix of all observed tags; diagonal equals tag coverage.
    tags=sorted(tag_works); matrix=[]
    for x in tags: matrix.append({"原始标签":x,**{y:(len(tag_works[x]) if x==y else pairs[tuple(sorted((x,y)))]) for y in tags}})
    write_csv("tag_cooccurrence_matrix.csv",["原始标签"]+tags,matrix)

    # Data quality/methodology summaries; no business-table writes are possible via query_only.
    byplat=Counter(w["platform"] for w in works); appplat=Counter(a["platform"] for a in appearances)
    qc=["# 分析数据质量", "", f"数据源：只读 SQLite `{DB.relative_to(ROOT).as_posix()}`；运行时作品数 {len(works)}，榜单出现记录 {len(appearances)}。", "",
        "| 平台 | 独立作品 | 榜单出现 | 一级题材数 | 有原始标签作品 |", "|---|---:|---:|---:|---:|"]
    for p in sorted(PLATFORM_NAMES):
        pw=[w for w in works if w["platform"]==p]; qc.append(f"| {PLATFORM_NAMES[p]} | {byplat[p]} | {appplat[p]} | {len({w['category'] for w in pw}) if pw else 0} | {sum(bool(w['original_tags']) for w in pw)} |")
    qc += ["", "## 限制", "", "- 该数据是定向采集榜单样本，不代表平台全站市场份额；三平台分母必须分别查看。晋江当前无男频样本。", "- 排名只在平台、榜单名、榜单类型、周期、一级题材组成的组内描述，不跨榜单或平台汇总。", "- 未匹配到分类的作品归入“未分类”；原始分类仅作来源值分布。男频未提供统一二级分类。", "- 原始标签保留字面原文，同作品标签去重，不合并近义词；状态标签需与内容标签分开解释。", "- 单次快照/榜单收录不能解释成增长趋势。阅读量、热度、推荐票等指标不在本阶段混算。", "- 排名四分位数使用线性插值；样本组出现次数少于 5 时标记样本不足。"]
    (OUT/"analytics_data_quality.md").write_text("\n".join(qc)+"\n",encoding="utf-8")
    methodology="""# 分析方法

## 数据源与筛选

从 `data/classification.sqlite3` 以 SQLite `mode=ro` 打开并启用 `query_only`。仅筛选 `works.gender='男频'`。作品身份按库中唯一键 `(platform, platform_work_id)` 计数；榜单表现读取 `rank_appearances` 每条记录。所有来源指标从数据库实时读取，不使用规划 CSV 填充。

## 市场分布

按平台与 `classification_json.unified_category_l1` 分组。作品数量按作品主键去重，占比的分母为该平台全部男频独立作品。榜单出现次数是出现记录数，覆盖数量是出现过榜单的去重作品数。原始分类分布以 `works.original_category` 原文列示。

## 榜单表现

严格按平台、榜单名、榜单类型、榜单周期、统一一级题材分组。统计出现数、作品去重数和有效排名数；均值、中位数、最佳/最差排名及使用线性插值的 P25/P75 均仅在该组内计算，排名越小越靠前。少于 5 条出现记录提示样本不足。不同平台及榜单的名次不构造统一分数。

## 原始标签

解析 `works.original_tags` 中的 JSON 数组或分隔文本。同作品同标签只保留一次，标签原文不做同义归并。频次单位为独立作品，覆盖率分母为全体男频作品。平台/题材分布存为 JSON 列。共现对按作品标签集合两两组合计数，支持度=共现作品数/全部男频独立作品数；矩阵对角线为标签覆盖作品数。已知连载、签约、完结等状态词标为状态标签，不作内容卖点解释。

## 词库结构化方案

审阅 9 份男频 DOCX 词库后，建议建立独立审核表（本阶段不写入数据库）：

| 字段 | 用途 |
|---|---|
| 标准概念 | 词库给出的概念名称，保留原文 |
| 所属维度 | 如题材、设定、人物、关系、情节机制等；待人工确认 |
| 同义表达 | 原文别名/表达列表，不自动并义 |
| 来源词库 | DOCX 文件名及版本/表格位置 |
| 适用题材 | 词库标题或人工审核指定范围 |
| 匹配规则 | 精确词面/边界/排除规则及版本 |
| 人工审核状态 | 待审核、通过、驳回、需补证；记录审核人和时间 |

词条层建议同时保留稳定 concept_id、原始词面、规则版本和审核证据。2860 个词面目前是候选资料，不是已验证特征；本阶段不批量写入 `content_features`，也不做 AI 语义识别。
"""
    (OUT/"analytics_methodology.md").write_text(methodology,encoding="utf-8")
    c.close()
    print(json.dumps({"works":len(works),"appearances":len(appearances),"tags":len(tags),"tag_pairs":len(tc),"out":str(OUT)},ensure_ascii=False))


if __name__ == "__main__": main()
