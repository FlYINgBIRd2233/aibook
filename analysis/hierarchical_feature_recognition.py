"""Author-tag-first, dimension-scoped recognition with a closed-set AI fallback."""
from __future__ import annotations
import json
import re
from collections import defaultdict
from typing import Any, Callable

from analysis import standard_feature_matcher as local

DIMENSIONS = ("主角人设", "人物关系", "核心设定", "剧情模式", "核心冲突", "情绪卖点")
TAG_REGION_MIN_COUNT = 3
HAN_CHARACTER = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002EBEF\U00030000-\U000323AF]")
TAG_FORMAT_BOUNDARY = " \t\r\n\u3000\ufeff\u200b【】[]［］()（）《》〈〉「」『』{}｛｝<>＜＞\"'`~～!！?？,，.。;；:：、·•|｜/／\\—–-_"
TAG_SEPARATORS = set("·•、，,|/｜／—–-；;+＋…")
TAG_BRACKETS = {"【": "】", "[": "]", "［": "］"}
TAG_SOFT_HAN_LIMIT = 6
TAG_BLOCK_BRACKETS = {**TAG_BRACKETS, "（": "）", "(": ")"}
TAG_ITEM_SEPARATORS = TAG_SEPARATORS | {"+", "＋", "…"}
TAG_PROSE_MARKERS = ("主角", "意外", "获得", "得到", "从此", "开启", "后来", "成为", "任你", "三年后", "王者归来", "权势滔天", "人生", "故事", "生而", "若是", "自强不息", "自放光芒", "受尽", "被", "亿万年前", "鸿蒙初开", "天地未分", "世界在", "作者有话", "作者的话", "系统提示", "新书")
TAG_SENTENCE_MARKERS = ("主角", "从此", "后来", "三年后", "任你", "王者归来", "权势滔天", "作者有话", "作者的话", "系统提示", "新书", "亿万年前", "鸿蒙初开", "天地未分")
TAG_PROMOTION_MARKERS = ("短剧", "原著", "改编", "独播")


def _author_tag_metadata(original_text: str) -> dict[str, Any]:
    """Return format-cleaned text and Han-character candidate metadata.

    The original text is always retained by callers; byte length is never used.
    """
    normalized = str(original_text or "").strip(TAG_FORMAT_BOUNDARY)
    chinese_count = len(HAN_CHARACTER.findall(normalized))
    other_count = max(0, len(normalized) - chinese_count)
    candidate_level = (
        "priority" if 1 <= chinese_count <= 8 else
        "extended" if 9 <= chinese_count <= 12 else
        "long_text" if chinese_count > 12 else None
    )
    meaningful = [ch for ch in normalized if not ch.isspace() and ch not in TAG_FORMAT_BOUNDARY]
    non_han_alphanumeric = any(ch.isalnum() and not HAN_CHARACTER.fullmatch(ch) for ch in meaningful)
    character_type = "non_chinese" if chinese_count == 0 else ("mixed" if non_han_alphanumeric else "chinese")
    return {
        "normalized_text": normalized,
        "chinese_char_count": chinese_count,
        "other_char_count": other_count,
        "character_count": len(normalized),
        "character_type": character_type,
        "candidate_level": candidate_level,
    }


def _split_author_tag_block(content: str, *, base_offset: int = 0) -> list[dict[str, Any]]:
    """Split one structural container into complete label items.

    Colon is treated as a split point only when followed by an explicit list
    separator, preserving ordinary explanatory colons as part of the phrase.
    """
    separators = set(TAG_ITEM_SEPARATORS)
    if any(c in content for c in ":：") and any(c in content.split(":", 1)[-1].split("：", 1)[-1] for c in TAG_ITEM_SEPARATORS):
        separators.update(":：")
    result = []
    start = 0
    i = 0
    while i <= len(content):
        if i == len(content) or content[i] in separators:
            left, right = start, i
            while left < right and content[left].isspace():
                left += 1
            while right > left and content[right - 1].isspace():
                right -= 1
            if left == right:
                return []
            result.append({"text": content[left:right], "start": base_offset + left, "end": base_offset + right})
            if i == len(content):
                break
            if content[i] == "…":
                while i < len(content) and content[i] == "…":
                    i += 1
            else:
                i += 1
            start = i
            continue
        i += 1
    return result


def _detect_author_tag_blocks(text: str) -> list[dict[str, Any]]:
    """Detect one leading structured block; weak one/two-item forms stay low confidence."""
    if not text:
        return []
    start = 0
    while start < len(text) and text[start].isspace():
        start += 1
    if start >= len(text):
        return []

    cursor = start
    groups: list[dict[str, Any]] = []
    units: list[dict[str, Any]] = []
    used_separator = False
    previous_bracketed = False
    ambiguous = False
    while cursor < len(text):
        unit_start = cursor
        bracketed = cursor < len(text) and text[cursor] in TAG_BLOCK_BRACKETS
        if bracketed:
            opener = text[cursor]
            close_at = text.find(TAG_BLOCK_BRACKETS[opener], cursor + 1)
            if close_at < 0:
                break
            content_start, content_end = cursor + 1, close_at
            unit_end = close_at + 1
            content = text[content_start:content_end]
        else:
            unit_end = cursor
            stop_chars = set("。！？!?：:\n\r \t\u3000\"'“”‘’") | set(TAG_BLOCK_BRACKETS.values()) | set(TAG_BLOCK_BRACKETS)
            while unit_end < len(text) and text[unit_end] not in TAG_SEPARATORS and text[unit_end] not in stop_chars:
                unit_end += 1
            if unit_end == cursor:
                break
            content_start, content_end = cursor, unit_end
            content = text[content_start:content_end]

        parsed = _split_author_tag_block(content, base_offset=content_start)
        if not parsed:
            break
        bad = False
        for part in parsed:
            value = part["text"].strip(TAG_FORMAT_BOUNDARY)
            metadata = _author_tag_metadata(value)
            count = metadata["chinese_char_count"]
            if not value or any(marker in value for marker in TAG_PROMOTION_MARKERS):
                bad = True
                break
            if not bracketed and any(marker in value for marker in TAG_PROSE_MARKERS):
                bad = True
                break
            if not bracketed and count > TAG_SOFT_HAN_LIMIT:
                ambiguous = True
            if bracketed and (any(mark in value for mark in "。！？!?\n\r")
                              or any(marker in value for marker in TAG_SENTENCE_MARKERS)
                              or (count > TAG_SOFT_HAN_LIMIT and any(marker in value for marker in TAG_PROSE_MARKERS))):
                ambiguous = True
            # Plain-text lists with sentence-like function words are not a tag
            # block, even if commas happen to split them into short fragments.
            if not bracketed and any(value.endswith(suffix) for suffix in ("了", "着", "的", "是", "在", "后", "却", "而", "吗")):
                bad = True
                break
        if bad:
            break

        unit = {"start": unit_start, "end": unit_end, "bracketed": bracketed, "content": content, "content_start": content_start, "parts": parsed}
        units.append(unit)
        for part in parsed:
            value = part["text"].strip(TAG_FORMAT_BOUNDARY)
            metadata = _author_tag_metadata(value)
            item_original = text[part["start"]:part["end"]]
            # For a single-label bracket, keep its exact brackets on the item.
            if bracketed and len(parsed) == 1:
                item_original = text[unit_start:unit_end]
            groups.append({
                "tag": metadata["normalized_text"], "normalized_text": metadata["normalized_text"],
                "original_text": item_original, "original_item": part["text"],
                "source_expression": content, **metadata,
                "start": part["start"], "end": part["end"],
                "evidence_text": text[part["start"]:part["end"]],
                "tag_order": len(groups) + 1,
            })
        cursor = unit_end
        previous_bracketed = bracketed

        if cursor >= len(text):
            break
        if text[cursor] in TAG_SEPARATORS:
            used_separator = True
            while cursor < len(text) and text[cursor] in TAG_SEPARATORS:
                cursor += 1
            while cursor < len(text) and text[cursor].isspace():
                cursor += 1
            if cursor >= len(text) or text[cursor] in TAG_SEPARATORS:
                break
            continue
        if text[cursor] in TAG_BLOCK_BRACKETS:
            continue
        if previous_bracketed and text[cursor].isspace():
            while cursor < len(text) and text[cursor].isspace():
                cursor += 1
            if cursor < len(text) and text[cursor] in TAG_BLOCK_BRACKETS:
                continue
        break

    if not groups:
        return []
    block_end = units[-1]["end"]
    block_text = text[start:block_end]
    explicit = any(unit["bracketed"] for unit in units)
    count = len(groups)
    if count >= TAG_REGION_MIN_COUNT and not ambiguous:
        confidence = "high" if explicit else "medium"
    elif explicit or used_separator:
        confidence = "low"
    else:
        return []
    if explicit and used_separator:
        method = "mixed_bracket_and_symbol"
    elif explicit and any(len(unit["parts"]) > 1 for unit in units):
        method = "bracket_internal_split"
    elif explicit:
        method = "bracket_sequence"
    else:
        method = "unbracketed_delimited_list"
    for group in groups:
        group.update({"original_block": block_text, "block_start": start, "block_end": block_end,
                      "detection_method": method, "confidence": confidence})
    return [{"original_block": block_text, "block_start": start, "block_end": block_end,
             "items": groups, "item_count": count, "confidence": confidence,
             "detection_method": method, "eligible": count >= TAG_REGION_MIN_COUNT and confidence != "low"}]


_AUTHOR_OPERATION_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("rating_status", re.compile(r"^(?:刚开分|新书(?:刚开分|开分)|(?:作品)?评分(?:刚开|已开|中)|开分(?:中|了)?)$")),
    ("contract_status", re.compile(r"^(?:已签约|成功签约|签约成功|签约中|作品已签约|已与(?:平台|网站)签约)$")),
    ("publication_status", re.compile(r"^(?:实体书已出|已出实体书|实体书出版|已出版|出版中|纸质书已出|实体出版)$")),
    ("update_schedule", re.compile(r"^(?:每(?:日|天)(?:上午|下午|晚上)?(?:(?:[0-2]?\d|[一二三四五六七八九十]+)点)?更新|每日(?:更新|更文)|日更(?:万字|\d+(?:万|千)?字)?|每周(?:更新)?\d+次|每月(?:更新)?\d+次)$")),
    ("promotion", re.compile(r"^(?:求(?:五星好评|五分好评|好评|收藏|推荐票|月票|票|订阅|打赏|追读)|跪求(?:好评|收藏|票|月票)|五星好评|欢迎收藏|求票|求收藏|求好评|求月票|求推荐票)$")),
    ("author_notice", re.compile(r"^(?:作者(?:公告|通知|的话|有话说)|作品公告|活动公告|宣传活动)$")),
)
_AUTHOR_OPERATION_SIGNALS = ("签约", "更新", "开分", "评分", "出版", "实体书", "求票", "收藏", "好评", "公告", "作者的话", "有话说", "活动")
_AUTHOR_CONTENT_SIGNALS = ("重生", "复仇", "穿越", "女主", "男主", "主角", "系统", "玄幻", "架空", "空间", "医毒", "追妻", "火葬场", "故事", "剧情", "权谋", "杀伐", "异能", "无敌")
_AUTHOR_OPERATION_PREFIX_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("rating_status", re.compile(r"(?:刚开分|新书(?:刚开分|开分)|(?:作品)?评分(?:刚开|已开|中)|开分(?:中|了))"), "评分状态的明确运营表达"),
    ("contract_status", re.compile(r"(?:已签约|成功签约|签约成功|签约中|作品已签约|已与(?:平台|网站)签约)"), "签约状态的明确运营表达"),
    ("publication_status", re.compile(r"(?:实体书已出|已出实体书|实体书出版|已出版|出版中|纸质书已出|实体出版)"), "出版状态的明确运营表达"),
    ("update_schedule", re.compile(r"(?:每(?:日|天)(?:上午|下午|晚上)?(?:(?:[0-2]?\d|[一二三四五六七八九十]+)点)?更新|每日(?:更新|更文)|日更(?:万字|\d+(?:万|千)?字)?|每周(?:更新)?\d+次|每月(?:更新)?\d+次)"), "更新频率或时间安排"),
    ("promotion", re.compile(r"(?:求(?:五星好评|五分好评|好评|收藏|推荐票|月票|票|订阅|打赏|追读)|跪求(?:好评|收藏|票|月票)|五星好评|欢迎收藏|求票|求收藏|求好评|求月票|求推荐票)"), "求票、收藏或评价等互动请求"),
    ("author_notice", re.compile(r"(?:作者(?:公告|通知|的话|有话说)|作品公告|活动公告|宣传活动)"), "作者公告或宣传活动"),
)


def _classify_author_operation_item(value: str) -> tuple[str, str] | None:
    """Classify only complete, explicit operational expressions, never a keyword hit alone."""
    normalized = _author_tag_metadata(value)["normalized_text"]
    for operation_type, rule in _AUTHOR_OPERATION_RULES:
        if rule.fullmatch(normalized):
            reasons = {
                "rating_status": "完整表达明确说明作品评分/开分状态。",
                "contract_status": "完整表达明确说明作品签约状态。",
                "publication_status": "完整表达明确说明出版或实体书状态。",
                "update_schedule": "完整表达明确给出更新安排。",
                "promotion": "完整表达属于求票、求收藏或求评价等运营请求。",
                "author_notice": "完整表达标记作者公告或宣传活动。",
            }
            return operation_type, reasons[operation_type]
    return None


def _leading_operation_item(text: str, start: int) -> dict[str, Any] | None:
    """Read one explicit unbracketed operational phrase at the current prefix boundary."""
    cursor = start
    while cursor < len(text) and text[cursor].isspace():
        cursor += 1
    if cursor >= len(text):
        return None
    for operation_type, pattern, reason in _AUTHOR_OPERATION_PREFIX_RULES:
        match = pattern.match(text, cursor)
        if not match:
            continue
        end = match.end()
        if operation_type == "author_notice":
            clause_end = re.search(r"[。！？!?\r\n]", text[end:])
            if clause_end:
                end += clause_end.start()
            else:
                end = len(text)
        # Notices retain their complete leading clause; other operation items stay bounded.
        value = text[cursor:end]
        meta = _author_tag_metadata(value)
        return {
            "tag": meta["normalized_text"], "normalized_text": meta["normalized_text"],
            "original_text": value, "original_item": value, "source_expression": value,
            **meta, "start": cursor, "end": end, "evidence_text": value,
            "tag_order": 0, "original_block": value, "block_start": cursor,
            "block_end": end, "detection_method": "leading_operation_phrase",
            "confidence": "high", "eligible": False,
            "operation_type": operation_type, "classification_reason": reason,
        }
    return None


def classify_author_preface(text: str) -> dict[str, Any]:
    """Route leading author expressions into content tags, operation records, or review candidates.

    The existing structural detector remains authoritative for tag blocks. This layer classifies
    each item conservatively and can recognize a small set of complete, explicit operational
    phrases at the current prefix boundary. It never scans through ordinary prose for later tags.
    """
    content_tags: list[dict[str, Any]] = []
    operation_infos: list[dict[str, Any]] = []
    uncertain_candidates: list[dict[str, Any]] = []
    blocks: list[dict[str, Any]] = []
    cursor = 0
    order = 0
    while cursor < len(text) and order < 100:
        block_candidates = _detect_author_tag_blocks(text[cursor:])
        if block_candidates:
            block = block_candidates[0]
            offset = cursor
            shifted = {**block, "block_start": block["block_start"] + offset,
                       "block_end": block["block_end"] + offset,
                       "items": []}
            unresolved_operation_signal = any(
                any(signal in item["normalized_text"] for signal in _AUTHOR_OPERATION_SIGNALS)
                and _classify_author_operation_item(item["normalized_text"]) is None
                for item in block["items"]
            )
            for item in block["items"]:
                order += 1
                shifted_item = {**item, "start": item["start"] + offset,
                                "end": item["end"] + offset,
                                "block_start": item["block_start"] + offset,
                                "block_end": item["block_end"] + offset,
                                "tag_order": order}
                shifted["items"].append(shifted_item)
                explicit_operation = _classify_author_operation_item(shifted_item["normalized_text"])
                if explicit_operation:
                    operation_type, reason = explicit_operation
                    operation_infos.append({**shifted_item, "classification": "author_operation",
                        "operation_type": operation_type, "classification_reason": reason,
                        "classification_confidence": "high"})
                    continue
                normalized = shifted_item["normalized_text"]
                has_operation_signal = any(signal in normalized for signal in _AUTHOR_OPERATION_SIGNALS)
                has_content_signal = any(signal in normalized for signal in _AUTHOR_CONTENT_SIGNALS)
                if has_operation_signal or unresolved_operation_signal:
                    reason = ("表达同时包含运营词和作品内容线索，不能只按关键词归为运营信息。"
                              if has_content_signal else
                              "出现运营相关词，但不是明确的状态/请求表达，需人工判断其语义。")
                    uncertain_candidates.append({**shifted_item, "classification": "needs_review",
                        "operation_type": None, "classification_reason": reason,
                        "classification_confidence": "low"})
                elif block["eligible"] and block["confidence"] in {"high", "medium"}:
                    content_tags.append({**shifted_item, "classification": "author_content_tag",
                        "classification_reason": "位于符合现有结构门槛的简介前置标签块，且未命中明确运营表达。",
                        "classification_confidence": block["confidence"]})
                else:
                    uncertain_candidates.append({**shifted_item, "classification": "needs_review",
                        "operation_type": None,
                        "classification_reason": "结构块未达到现有高/中置信内容标签门槛；保留原文等待人工判断。",
                        "classification_confidence": "low"})
            blocks.append(shifted)
            cursor += block["block_end"]
            continue

        operation = _leading_operation_item(text, cursor)
        if operation:
            order += 1
            operation["tag_order"] = order
            operation_infos.append({**operation, "classification": "author_operation",
                "classification_confidence": "high"})
            cursor = operation["end"]
            # Continue only across separators; the next segment must itself be a known prefix item.
            while cursor < len(text) and (text[cursor].isspace() or text[cursor] in "，,。；;|｜·•、"):
                cursor += 1
            continue
        break

    return {"content_tags": content_tags, "operation_infos": operation_infos,
            "uncertain_candidates": uncertain_candidates, "blocks": blocks,
            "ignored_prose": bool(text.strip()) and not (content_tags or operation_infos or uncertain_candidates)}


def _concept_tags(text: str) -> list[dict[str, Any]]:
    """Return only high/medium-confidence author content tags; operational text is excluded."""
    return classify_author_preface(text)["content_tags"]


def _map_author_tags(tags: list[dict[str, Any]], concepts: list[dict[str, Any]], source_file: str) -> tuple[list[dict], list[dict]]:
    mapped, unmatched = [], []
    indexes = []
    for c in concepts:
        terms = [c["standard_concept_name"], *local._split_terms(c.get("original_keywords", ""))]
        indexes.append((c, {local._normalize(x) for x in terms if local._normalize(x)}))
    for tag in tags:
        nt = local._normalize(tag["tag"])
        candidates = []
        for c, terms in indexes:
            if nt and (nt in terms or any(len(nt) >= 2 and nt == term for term in terms)):
                candidates.append(c)
        # Allow explicit synonym/abbreviation only when exact normalized term match exists.
        if candidates:
            for c in candidates:
                mapped.append({"standard_concept_id": c["standard_concept_id"],
                    "standard_concept_name": c["standard_concept_name"], "dimension": c["dimension"],
                    "source_dictionary": source_file, "original_keyword": tag["tag"],
                    "matched_keyword": tag["tag"], "evidence_text": tag["evidence_text"],
                    "evidence_start": tag["start"], "evidence_end": tag["end"],
                    "original_block": tag.get("original_block", ""),
                    "original_item": tag.get("original_item", tag.get("tag", "")),
                    "block_start": tag.get("block_start"), "block_end": tag.get("block_end"),
                    "tag_order": tag.get("tag_order"),
                    "detection_method": tag.get("detection_method", ""),
                    "detection_confidence": tag.get("confidence", ""),
                    "matching_method": "author_leading_tag_exact", "confidence": 0.95,
                    "review_status": "pending", "match_status": "matched"})
        else:
            unmatched.append({**tag, "match_status": "unmatched"})
    # Deduplicate tags that map repeatedly to the same standard concept.
    unique = {}
    for row in mapped:
        unique.setdefault((row["standard_concept_id"], row["evidence_start"], row["evidence_end"]), row)
    return list(unique.values()), unmatched


def build_fallback_messages(*, description: str, channel: str, genre: str,
                            dictionary_sources: list[str], local_results: list[dict],
                            missing_dimensions: list[str], concepts: list[dict[str, Any]]) -> list[dict[str, str]]:
    allowed = [{k: c.get(k, "") for k in ("standard_concept_id", "standard_concept_name", "dimension", "subcategory", "applicability_rule")}
               for c in concepts if c.get("dimension") in missing_dimensions]
    system = (
        "你是作品简介的标准概念补全器。只处理请求中列明的空缺维度。已完成维度不得修改。"
        "只能从 allowed_concepts 中选择标准概念ID，不得新增/改名/跨维度。证据必须逐字来自简介。"
        "证据不足时返回空数组。严格JSON：{\"dimension_results\":[{\"dimension\":\"...\",\"concepts\":[{\"standard_concept_id\":\"...\",\"evidence_text\":\"...\",\"reason\":\"...\"}]}]}"
    )
    user = json.dumps({"description": description, "channel": channel, "unified_genre": genre,
        "dictionary_sources": dictionary_sources, "completed_local_dimensions": local_results,
        "missing_dimensions": missing_dimensions, "allowed_concepts": allowed}, ensure_ascii=False)
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def validate_fallback(payload: Any, *, description: str, missing_dimensions: list[str],
                      allowed_concepts: list[dict[str, Any]]) -> tuple[list[dict], list[dict]]:
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not isinstance(payload, dict) or set(payload) != {"dimension_results"} or not isinstance(payload["dimension_results"], list):
        raise ValueError("invalid fallback JSON shape")
    allowed = {x["standard_concept_id"]: x for x in allowed_concepts}
    accepted, rejected = [], []
    seen = set()
    for block in payload["dimension_results"]:
        dim = block.get("dimension") if isinstance(block, dict) else None
        if (not isinstance(block, dict) or set(block) != {"dimension", "concepts"}
                or dim not in missing_dimensions or not isinstance(block.get("concepts"), list)):
            rejected.append({"dimension": dim, "reason": "dimension not requested or invalid block"}); continue
        for item in block["concepts"]:
            if not isinstance(item, dict) or set(item) != {"standard_concept_id", "evidence_text", "reason"}:
                rejected.append({"dimension": dim, "reason": "invalid concept object shape"}); continue
            cid = item.get("standard_concept_id") if isinstance(item, dict) else None
            evidence = item.get("evidence_text") if isinstance(item, dict) else None
            reason = item.get("reason", "") if isinstance(item, dict) else ""
            concept = allowed.get(cid)
            if not concept:
                rejected.append({"dimension": dim, "standard_concept_id": cid, "reason": "unknown standard concept ID"}); continue
            if concept.get("dimension") != dim:
                rejected.append({"dimension": dim, "standard_concept_id": cid, "reason": "concept belongs to another dimension"}); continue
            if not isinstance(evidence, str) or not evidence or evidence not in description:
                rejected.append({"dimension": dim, "standard_concept_id": cid, "reason": "evidence absent from source description"}); continue
            key = (dim, cid)
            if key in seen:
                rejected.append({"dimension": dim, "standard_concept_id": cid, "reason": "duplicate concept"}); continue
            seen.add(key)
            start = description.find(evidence)
            accepted.append({"standard_concept_id": cid, "standard_concept_name": concept["standard_concept_name"],
                "dimension": dim, "evidence_text": evidence, "evidence_start": start,
                "evidence_end": start + len(evidence), "reason": str(reason),
                "matching_method": "deepseek_fallback", "review_status": "pending"})
    return accepted, rejected


def recognize_work(*, work: dict[str, Any], scope_map_path=None, dictionary=None,
                   classification_dictionary=None, approved_expansions_path=None,
                   fallback_provider: Callable | None = None) -> dict[str, Any]:
    data = dictionary or local.load_standard_dictionary()
    author_preface = classify_author_preface(work.get("description", ""))
    author_tag_blocks = author_preface["blocks"]
    scope = local.get_dictionary_by_scope(channel=work.get("channel", ""), genre=work.get("genre", ""),
        original_category=work.get("original_category", ""),
        scope_map_path=scope_map_path or local.DEFAULT_SCOPE_MAP,
        classification_dictionary=classification_dictionary)
    empty = {d: [] for d in DIMENSIONS}
    if scope["status"] != "matched":
        return {"work_pk": str(work.get("work_pk", "")), "dictionary_sources": [],
            "dimension_results": empty, "recognition_sources": {"author_tags": [], "local_dictionary": [], "deepseek_fallback": []},
            "author_tag_blocks": author_tag_blocks,
            "author_operation_infos": author_preface["operation_infos"],
            "author_tag_uncertain_candidates": author_preface["uncertain_candidates"],
            "dimension_status": {d: "needs_confirmation" for d in DIMENSIONS},
            "unmatched_author_tags": [], "scope_status": "needs_confirmation", "scope_reason": scope.get("reason"),
            "fallback_rejected": []}
    source_files = scope["source_dictionaries"]
    concepts = [c for source in source_files for c in local.get_concepts_by_dictionary(source, dictionary=data)]
    extracted_tags = author_preface["content_tags"]
    author_matches, unmatched = _map_author_tags(extracted_tags, concepts, "|".join(source_files))
    for row in author_matches:
        row["work_pk"] = str(work.get("work_pk", ""))
    by_dim = {d: [] for d in DIMENSIONS}
    for item in author_matches:
        if item["dimension"] in by_dim:
            by_dim[item["dimension"]].append(item)
    # Author tags have first priority. Local full-description search is the
    # fallback only for dimensions still empty after explicit author tags.
    local_rows = []
    if not extracted_tags:
        raw = local.match_description(work_pk=work.get("work_pk", ""), description=work.get("description", ""),
                channel=work.get("channel", ""), genre=work.get("genre", ""),
                original_category=work.get("original_category", ""), scope_map_path=scope_map_path or local.DEFAULT_SCOPE_MAP,
                dictionary=data, classification_dictionary=classification_dictionary,
                approved_expansions_path=approved_expansions_path or local.DEFAULT_APPROVED_EXPANSIONS,
                work_title=work.get("title", ""))
        for m in raw.get("matches", []):
            if m["dimension"] in by_dim:
                row = {**m, "matching_method": "word_local_after_author_tags"}
                by_dim[m["dimension"]].append(row); local_rows.append(row)
    missing = [d for d in DIMENSIONS if not by_dim[d]]
    fallback_rows, rejected = [], []
    # A blank dimension is not by itself evidence for AI. Require a non-generic
    # textual clue in that dimension's allowed vocabulary or a leading tag.
    description = work.get("description", "")
    unresolved_clues = {}
    local_norm = local._normalize(description)
    for dim in missing:
        clue_terms = {local._normalize(term) for c in concepts if c["dimension"] == dim
                      for term in [c.get("standard_concept_name", ""), *local._split_terms(c.get("original_keywords", ""))]
                      if len(local._normalize(term)) >= 3 and local._normalize(term) not in local.LOW_SPECIFICITY_TERMS}
        hits = []
        for term in clue_terms:
            if not term or term not in local_norm:
                continue
            pos_norm = local_norm.find(term)
            _, starts, ends = local._normalize_with_offsets(description)
            if pos_norm >= len(starts):
                continue
            start, end = starts[pos_norm], ends[min(len(ends) - 1, pos_norm + len(term) - 1)]
            if local._evidence_exclusion(description, start, end, term):
                continue
            hits.append(term)
        if hits:
            unresolved_clues[dim] = hits[:12]
    if fallback_provider and unresolved_clues:
        missing_with_clues = list(unresolved_clues)
        allowed = [c for c in concepts if c["dimension"] in missing_with_clues]
        messages = build_fallback_messages(description=work.get("description", ""), channel=work.get("channel", ""),
            genre=work.get("genre", ""), dictionary_sources=source_files,
            local_results=[{"dimension": d, "concepts": by_dim[d]} for d in DIMENSIONS if by_dim[d]],
            missing_dimensions=missing_with_clues, concepts=allowed)
        payload = fallback_provider(messages)
        fallback_rows, rejected = validate_fallback(payload, description=work.get("description", ""),
            missing_dimensions=missing_with_clues, allowed_concepts=allowed)
        for item in fallback_rows:
            by_dim[item["dimension"]].append(item)
    # Attach an explicit automatic quality decision to every relation candidate.
    # This is independent of the legacy human-review status and never sets approved.
    for dim, items in by_dim.items():
        for item in items:
            cid = str(item.get("standard_concept_id") or "")
            concept = data["by_id"].get(cid)
            evidence = item.get("evidence_text") or ""
            start, end = item.get("evidence_start"), item.get("evidence_end")
            invalid = []
            if not concept:
                invalid.append("unknown_standard_concept_id")
            elif concept.get("dimension") != dim or item.get("dimension") != dim:
                invalid.append("dimension_mismatch")
            source_dictionary = item.get("source_dictionary") or (concept or {}).get("source_file", "")
            if source_dictionary not in source_files:
                invalid.append("dictionary_outside_confirmed_scope")
            if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end <= start or description[start:end] != evidence or not evidence:
                invalid.append("evidence_not_exactly_located")
            method=item.get("matching_method","")
            if method in {"author_leading_tag_exact","word_local_after_author_tags","word_original_keyword"}:
                keyword=item.get("matched_keyword") or item.get("original_keyword") or ""
                if not keyword or local._normalize(keyword) not in local._normalize(evidence):
                    invalid.append("matched_keyword_not_supported_by_evidence")
            if invalid:
                item["auto_quality_status"] = "rejected"
                item["auto_quality_reason"] = ";".join(invalid)
            else:
                confidence = item.get("confidence")
                try:
                    confidence = float(confidence) if confidence is not None else None
                except (TypeError, ValueError):
                    confidence = None
                if item.get("match_status", "matched") != "matched" or confidence is None or confidence < 0.8:
                    item["auto_quality_status"] = "auto_uncertain"
                    item["auto_quality_reason"] = "证据可定位，但匹配状态或置信度不足以自动接受。"
                else:
                    item["auto_quality_status"] = "auto_accepted"
                    item["auto_quality_reason"] = "标准ID、维度、确认词库范围及简介证据位置均通过校验，且匹配状态明确。"
    statuses = {d: ("matched" if by_dim[d] else "unmatched") for d in DIMENSIONS}
    return {"work_pk": str(work.get("work_pk", "")), "dictionary_sources": source_files,
        "dimension_results": by_dim, "recognition_sources": {"author_tags": author_matches,
            "local_dictionary": local_rows, "deepseek_fallback": fallback_rows},
        "author_tag_blocks": author_tag_blocks,
        "author_operation_infos": author_preface["operation_infos"],
        "author_tag_uncertain_candidates": author_preface["uncertain_candidates"],
        "dimension_status": statuses, "unmatched_author_tags": unmatched,
        "scope_status": "matched", "fallback_rejected": rejected,
        "unresolved_dimension_clues": unresolved_clues,
        "insufficient_information_dimensions": [d for d in missing if d not in unresolved_clues],
        "fallback_requested_dimensions": list(unresolved_clues) if fallback_provider else []}


def to_import_records(result: dict[str, Any], *, dictionary=None,
                      dictionary_version: str = "word-standard-final-522-v1",
                      recognition_version: str = "hierarchical-v1.1") -> list[dict[str, Any]]:
    """Flatten recognized candidates into the explicit, auditable DB payload shape."""
    data = dictionary or local.load_standard_dictionary()
    records=[]
    for dimension in DIMENSIONS:
        for item in result.get("dimension_results", {}).get(dimension, []):
            cid=str(item.get("standard_concept_id") or "")
            concept=data["by_id"].get(cid)
            records.append({
                "work_pk": int(result["work_pk"]),
                "standard_concept_id": cid,
                "standard_concept_name": item.get("standard_concept_name") or (concept or {}).get("standard_concept_name", ""),
                "dimension": dimension,
                "source_dictionary": item.get("source_dictionary") or (concept or {}).get("source_file", ""),
                "applicable_dictionary_sources": list(result.get("dictionary_sources", [])),
                "recognition_source": item.get("matching_method", ""),
                "matching_method": item.get("matching_method", ""),
                "matched_keyword": item.get("matched_keyword") or item.get("original_keyword", ""),
                "recognition_version": recognition_version,
                "dictionary_version": dictionary_version,
                "evidence_text": item.get("evidence_text", ""),
                "evidence_start": item.get("evidence_start"),
                "evidence_end": item.get("evidence_end"),
                "auto_quality_status": item.get("auto_quality_status", "rejected"),
                "auto_quality_reason": item.get("auto_quality_reason", "recognition result missing quality decision"),
                "confidence": item.get("confidence"),
                "match_status": item.get("match_status", "matched"),
            })
    return records
