"""Curated rank monitor catalog from the user's supplied URL list."""

from __future__ import annotations

import argparse
import json

from ingestion.database import connect


QIDIAN_CATEGORIES = [
    ("chn21", "玄幻"), ("chn1", "奇幻"), ("chn2", "武侠"), ("chn22", "仙侠"),
    ("chn4", "都市"), ("chn15", "现实"), ("chn6", "军事"), ("chn5", "历史"),
    ("chn7", "游戏"), ("chn8", "体育"), ("chn9", "科幻"),
    ("chn20109", "诸天无限"), ("chn10", "悬疑灵异"), ("chn12", "轻小说"),
]
FANQIE_MALE = [
    ("1141", "西方奇幻"), ("1140", "东方仙侠"), ("8", "科幻末世"), ("261", "都市日常"),
    ("124", "都市修真"), ("1014", "都市高武"), ("273", "历史古代"), ("27", "战神赘婿"),
    ("263", "都市种田"), ("258", "传统玄幻"), ("272", "历史脑洞"), ("539", "悬疑脑洞"),
    ("262", "都市脑洞"), ("257", "玄幻脑洞"), ("751", "悬疑灵异"), ("504", "抗战谍战"),
    ("746", "游戏体育"), ("718", "动漫衍生"), ("1016", "男频衍生"),
]
FANQIE_FEMALE_READ = [
    ("1139", "古风世情"), ("8", "科幻末世"), ("746", "游戏体育"), ("1015", "女频衍生"),
    ("248", "玄幻言情"), ("23", "种田"), ("79", "年代"), ("267", "现言脑洞"),
    ("246", "宫斗宅斗"), ("539", "悬疑脑洞"), ("253", "古言脑洞"), ("24", "快穿"),
    ("749", "青春甜宠"), ("745", "星光璀璨"), ("747", "女频悬疑"), ("750", "职场婚恋"),
    ("748", "豪门总裁"), ("1017", "民国言情"),
]
FANQIE_FEMALE_NEW = [item for item in FANQIE_FEMALE_READ if item[0] not in {"1139", "8"}]
JJ_CATEGORIES = [
    "古代言情", "现代言情", "古代穿越", "现代都市纯爱", "现代幻想纯爱", "古代纯爱",
    "衍生纯爱", "幻想现言", "奇幻言情", "未来游戏悬疑", "百合", "无 CP", "二次元言情",
    "衍生言情", "衍生无 CP", "未来幻想纯爱", "原创轻小说", "多元",
]
FANQIE_CHECK_READY_CODES = {
    "rank_1_2_1141",  # Existing verified control target.
    "rank_1_2_1140",  # Male reading / Oriental Xianxia.
    "rank_1_1_1141",  # Male new books / Western Fantasy.
    "rank_0_2_1139",  # Female reading / Ancient-style romance.
}
FANQIE_VERIFIED_CODES = {
    "rank_1_2_1141",
    "rank_1_2_1140",
    "rank_1_1_1141",
    "rank_0_2_1139",
}
QIDIAN_VERIFIED_CODES = {"sign_new_book_chn21"}
QIMAO_VERIFIED_CODES = {"boy_hot_month"}
JJWXC_DRY_RUN_VERIFIED_CODES = {"monthly_orderstr_5"}
CATALOG_ENABLED_CODES = {
    "qidian": QIDIAN_VERIFIED_CODES,
    "qimao": QIMAO_VERIFIED_CODES,
    "fanqie": FANQIE_VERIFIED_CODES | FANQIE_CHECK_READY_CODES,
    "jjwxc": JJWXC_DRY_RUN_VERIFIED_CODES,
}


def _target(platform: str, code: str, name: str, kind: str, period: str, channel: str | None,
            category: str | None, url: str, update_rule: dict | None = None) -> dict:
    return {"platform_code": platform, "definition_code": code, "board_name": name,
            "board_type": kind, "period_type": period, "channel": channel,
            "source_category": category, "source_url": url, "update_rule": update_rule}


def platform_integration_status(platform_code: str) -> tuple[str, str]:
    """Platform-level readiness, independent from individual rank definitions."""
    if platform_code == "fanqie":
        return "integrated", "已接入统一采集与入库"
    if platform_code == "qidian":
        return "integrated", "签约新书榜 chn21 已接入采集与入库"
    if platform_code == "qimao":
        return "partial", "男频大热月榜已适配并启用，首次正式采集待验证"
    if platform_code == "jjwxc":
        return "partial", "Jinjiang monthly dry-run passed for 3 works; formal ingestion awaits user confirmation"
    return "not_integrated", "平台尚未接入"


def rank_targets() -> list[dict]:
    rows: list[dict] = []
    # Qidian URLs are direct mappings from the supplied channel IDs.
    for kind, label, path in (("new_book", "签约新书榜", "signNewBkAll"), ("monthly_ticket", "月票榜", "yuepiao")):
        rows.append(_target("qidian", "sign_new_book_all" if kind == "new_book" else "yuepiao_all", f"{label}·总榜", kind,
                            "week" if kind == "new_book" else "month", None, None,
                            f"https://www.qidian.com/rank/{path}/" if kind == "new_book"
                            else "https://www.qidian.com/rank/yuepiao/month10/",
                            {"period_parameter": "monthN", "month_reference_only": "month10"} if kind == "monthly_ticket" else None))
        for chn, category in QIDIAN_CATEGORIES:
            url = f"https://www.qidian.com/rank/{path}/{chn}/" if kind == "new_book" else f"https://www.qidian.com/rank/yuepiao/{chn}/month10/"
            rows.append(_target("qidian", f"sign_new_book_{chn}" if kind == "new_book" else f"yuepiao_{chn}", f"{label}·{category}", kind,
                                "week" if kind == "new_book" else "month", chn, category, url,
                                {"period_parameter": "monthN", "month_reference_only": "month10"} if kind == "monthly_ticket" else None))
    # Qimao targets are separated by gender, board type and period.
    for gender, channel in (("boy", "男生"), ("girl", "女生")):
        for typ, type_name in (("hot", "大热榜"), ("new", "新书榜")):
            for period, period_name in (("date", "日榜"), ("month", "月榜")):
                suffix = "/" if typ != "new" or gender != "boy" or period != "date" else ""
                url = f"https://www.qimao.com/paihang/{gender}/{typ}/{period}{suffix}"
                rows.append(_target("qimao", f"{gender}_{typ}_{period}", f"{channel}·{type_name}·{period_name}",
                                    typ, "day" if period == "date" else "month", channel, None, url))
    # Fanqie category IDs and type codes come directly from the supplied URLs.
    for audience, channel, categories in (("1", "男频", FANQIE_MALE), ("0", "女频", FANQIE_FEMALE_READ)):
        for typ_code, typ, name in (("2", "reading", "阅读榜"), ("1", "new_book", "新书榜")):
            use_categories = categories if typ_code == "2" else (FANQIE_MALE if audience == "1" else FANQIE_FEMALE_NEW)
            for cat_id, category in use_categories:
                source_id = f"{audience}_{typ_code}_{cat_id}"
                code = f"rank_{source_id}"
                rows.append(_target("fanqie", code, f"{channel}{name}·{category}", typ, "day", channel, category,
                                    f"https://fanqienovel.com/rank/{source_id}"))
    jj_new_url = "https://www.jjwxc.net/topten.php?orderstr=17&t=0"
    for index, category in enumerate(JJ_CATEGORIES, start=1):
        rows.append(_target("jjwxc", f"new_hand_{index:02d}", f"新手金榜·{category}", "new_hand", "unknown",
                            None, category, jj_new_url,
                            {"page_contains_all_categories": True, "category_index": index}))
    rows.append(_target("jjwxc", "monthly_orderstr_5", "月榜·全分类总榜", "monthly", "month", None, None,
                        "https://www.jjwxc.net/topten.php?orderstr=5&t=0"))
    return rows


def ensure_schema(cursor) -> None:
    additions = {
        "source_category": "VARCHAR(200) NULL AFTER channel",
        "integration_status": "VARCHAR(30) NOT NULL DEFAULT 'not_integrated' AFTER source_semantics_status",
        "check_supported": "TINYINT(1) NOT NULL DEFAULT 0 AFTER integration_status",
        "execute_supported": "TINYINT(1) NOT NULL DEFAULT 0 AFTER check_supported",
        "update_rule_json": "JSON NULL AFTER execute_supported",
    }
    for name, definition in additions.items():
        cursor.execute("SELECT 1 FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='rank_definition' AND column_name=%s", (name,))
        if not cursor.fetchone():
            cursor.execute(f"ALTER TABLE rank_definition ADD COLUMN `{name}` {definition}")


def apply_catalog() -> dict:
    targets = rank_targets()
    conn = connect()
    try:
        with conn.cursor() as cursor:
            ensure_schema(cursor)
            cursor.execute("SELECT platform_id,platform_code FROM platform")
            platform_ids = {row["platform_code"]: int(row["platform_id"]) for row in cursor.fetchall()}
            missing = sorted({row["platform_code"] for row in targets} - platform_ids.keys())
            if missing:
                raise RuntimeError(f"platform table missing codes: {missing}")
            for target in targets:
                platform_id = platform_ids[target["platform_code"]]
                code = target["definition_code"]
                # Capabilities belong to individual boards, not the platform.
                check_supported = (target["platform_code"] == "fanqie" and code in FANQIE_CHECK_READY_CODES) or (target["platform_code"] == "jjwxc" and code in JJWXC_DRY_RUN_VERIFIED_CODES)
                execute_supported = (
                    target["platform_code"] == "fanqie" and code in FANQIE_VERIFIED_CODES
                ) or (target["platform_code"] == "qidian" and code in QIDIAN_VERIFIED_CODES) \
                  or (target["platform_code"] == "qimao" and code in QIMAO_VERIFIED_CODES)
                enabled = code in CATALOG_ENABLED_CODES.get(target["platform_code"], set())
                update_json = json.dumps(target["update_rule"], ensure_ascii=False) if target["update_rule"] else None
                cursor.execute(
                    """INSERT INTO rank_definition
                       (platform_id,definition_code,board_name,board_type,period_type,channel,source_category,
                        source_url,source_semantics_status,integration_status,check_supported,execute_supported,
                        update_rule_json,notes,is_active)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'confirmed',%s,%s,%s,%s,%s,%s)
                       ON DUPLICATE KEY UPDATE board_name=VALUES(board_name),board_type=VALUES(board_type),
                        period_type=VALUES(period_type),channel=VALUES(channel),source_category=VALUES(source_category),
                        source_url=VALUES(source_url),source_semantics_status='confirmed',
                        integration_status=VALUES(integration_status),check_supported=VALUES(check_supported),
                        execute_supported=VALUES(execute_supported),update_rule_json=VALUES(update_rule_json),is_active=VALUES(is_active)""",
                    (platform_id, code, target["board_name"], target["board_type"], target["period_type"],
                     target["channel"], target["source_category"], target["source_url"],
                      "production_pending" if (target["platform_code"] == "qimao" and code in QIMAO_VERIFIED_CODES) or (target["platform_code"] == "jjwxc" and code in JJWXC_DRY_RUN_VERIFIED_CODES) else "verified" if execute_supported else "check_ready" if check_supported else "not_integrated",
                     int(check_supported), int(execute_supported), update_json,
                     "目录来自用户提供的网址清单；晋江新手金榜分类共享页面但独立监控。", int(enabled)),
                )
            # Historical/extra definitions are not deleted, but inactive so the catalog remains faithful.
            by_platform: dict[str, list[str]] = {}
            for platform_code, code in ((r["platform_code"], r["definition_code"]) for r in targets):
                by_platform.setdefault(platform_code, []).append(code)
            for platform_code, codes in by_platform.items():
                marks = ",".join(["%s"] * len(codes))
                cursor.execute(f"UPDATE rank_definition SET is_active=0 WHERE platform_id=%s AND definition_code NOT IN ({marks})", (platform_ids[platform_code], *codes))
        conn.commit()
        return {"target_count": len(targets), "by_platform": {code: sum(r["platform_code"] == code for r in targets) for code in platform_ids}}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="apply additive schema and catalog updates")
    args = parser.parse_args()
    if not args.apply:
        raise SystemExit("Pass --apply to write the catalog to MySQL")
    print(json.dumps(apply_catalog(), ensure_ascii=False))
