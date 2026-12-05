from __future__ import annotations
import json
from pathlib import Path
from typing import Any
from novelscope_paths import PROJECT_ROOT, classification_resource_path

ROOT = PROJECT_ROOT
DEFAULT_MAPPING_PATH = classification_resource_path("unified_subcategory_mapping_all_channels_v1.json")
REQUIRED_CHANNELS = {"male", "female"}
REQUIRED_PLATFORMS = {"fanqie", "qidian", "qimao", "jjwxc"}

class MappingConfigurationError(ValueError):
    pass

def load_mapping(path: str | Path = DEFAULT_MAPPING_PATH) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MappingConfigurationError(f"cannot load unified category mapping: {exc}") from exc
    if not isinstance(data, dict) or not data.get("mapping_version"):
        raise MappingConfigurationError("mapping_version is required")
    channels = data.get("channels")
    if not isinstance(channels, dict) or set(channels) != REQUIRED_CHANNELS:
        raise MappingConfigurationError("mapping must define male and female channels")
    ids: set[tuple[str, str]] = set()
    source_owner: dict[tuple[str, str, str, str], str] = {}
    for channel, block in channels.items():
        if not isinstance(block, dict) or not isinstance(block.get("groups"), list):
            raise MappingConfigurationError(f"{channel}.groups must be a list")
        for group in block["groups"]:
            if not isinstance(group, dict):
                raise MappingConfigurationError(f"invalid group in {channel}")
            ident, genre, label = (group.get(k) for k in ("unified_subcategory_id", "genre", "display_name"))
            if not all(isinstance(v, str) and v.strip() for v in (ident, genre, label)):
                raise MappingConfigurationError(f"group in {channel} requires id, genre and display_name")
            if group.get("channel") != channel:
                raise MappingConfigurationError(f"group {ident} channel mismatch")
            if (channel, ident) in ids:
                raise MappingConfigurationError(f"duplicate unified_subcategory_id: {channel}/{ident}")
            ids.add((channel, ident))
            sources = group.get("source_categories")
            if not isinstance(sources, list) or not sources:
                raise MappingConfigurationError(f"group {ident} requires source_categories")
            seen_local=set()
            for src in sources:
                if not isinstance(src, dict):
                    raise MappingConfigurationError(f"invalid source identity in {ident}")
                platform, category = src.get("platform"), src.get("original_category")
                if platform not in REQUIRED_PLATFORMS or not isinstance(category, str) or not category.strip():
                    raise MappingConfigurationError(f"incomplete source identity in {ident}")
                pair=(channel, genre, platform, category)
                if pair in seen_local:
                    raise MappingConfigurationError(f"duplicate source identity in {ident}: {pair}")
                seen_local.add(pair)
                owner=source_owner.get(pair)
                if owner and owner != ident:
                    raise MappingConfigurationError(f"source identity maps to multiple IDs: {pair}")
                source_owner[pair]=ident
            if group.get("mapping_status") not in {"mapped", "unmapped_passthrough"}:
                raise MappingConfigurationError(f"invalid mapping_status for {ident}")
        enabled=block.get("enabled_for_creation")
        if not isinstance(enabled, bool):
            raise MappingConfigurationError(f"{channel}.enabled_for_creation must be boolean")
    return data

def categories_for_channel(channel: str, *, genre: str | None = None, include_unmapped: bool = False,
                          path: str | Path = DEFAULT_MAPPING_PATH) -> dict[str, Any]:
    if channel not in REQUIRED_CHANNELS:
        raise ValueError("invalid channel")
    data=load_mapping(path); block=data["channels"][channel]
    groups=[g for g in block["groups"] if genre is None or g["genre"]==genre]
    genres=sorted({g["genre"] for g in block["groups"]})
    unmatched={}
    source_works: dict[tuple[str | None, str, str], set[int]] = {}
    configured_status = {
        (g["genre"], source["platform"], source["original_category"]): g["mapping_status"]
        for g in block["groups"] for source in g["source_categories"]
    }
    if include_unmapped:
        from webapp.content_features import resolve_creation_work_scope
        try:
            scope_rows=resolve_creation_work_scope(channel,genre=genre or "",include_ineligible=True)
        except (OSError,ValueError,KeyError) as exc:
            scope_rows=[]
            source_state={"status":"unavailable","reason":str(exc)}
        else:
            source_state={"status":"available","reason":None}
            for row in scope_rows:
                identity=(row["unified_genre"],row["platform"],row["original_category_value"])
                if not identity[2]:
                    continue
                source_works.setdefault(identity, set()).add(int(row["work_pk"]))
            for identity, work_pks in source_works.items():
                if identity in configured_status:
                    continue
                reason = "topic_pending" if not identity[0] else "no_exact_subcategory_rule"
                item=unmatched.setdefault(identity,{"genre":identity[0],"platform":identity[1],
                    "original_category":identity[2],"work_pks":set(),"mapping_status":"unmapped",
                    "unmapped_reason":reason})
                item["work_pks"].update(work_pks)
    else:
        source_state={"status":"not_requested","reason":None}
    configured_mapped = {(g["genre"],s["platform"],s["original_category"])
                         for g in block["groups"] if g["mapping_status"] == "mapped"
                         for s in g["source_categories"]}
    configured_passthrough = {(g["genre"],s["platform"],s["original_category"])
                              for g in block["groups"] if g["mapping_status"] == "unmapped_passthrough"
                              for s in g["source_categories"]}
    observed_configured = (set(source_works) & set(configured_mapped | configured_passthrough))
    observed_mapped = observed_configured & configured_mapped
    observed_passthrough = observed_configured & configured_passthrough
    pending_identities = {key for key in source_works if not key[0]}
    unmatched_identities = set(unmatched)
    rule_summary = {
        "configured_source_rule_count": len(configured_mapped | configured_passthrough),
        "configured_mapped_rule_count": len(configured_mapped),
        "configured_passthrough_rule_count": len(configured_passthrough),
        "observed_configured_category_count": len(observed_configured),
        "observed_mapped_category_count": len(observed_mapped),
        "observed_passthrough_category_count": len(observed_passthrough),
        "observed_unconfigured_category_count": len(unmatched_identities - pending_identities),
        "topic_pending_category_count": len(pending_identities),
        "configured_rules_without_current_sample_count": len((configured_mapped | configured_passthrough) - set(source_works)),
        "unique_configured_work_count": len({work_pk for key in observed_configured for work_pk in source_works[key]}),
    }
    return {"channel":channel,"mapping_version":data["mapping_version"],"genres":genres,
            "items":[{"channel":channel,"genre":g["genre"],"unified_subcategory_id":g["unified_subcategory_id"],
                      "display_name":g["display_name"],"mapping_version":data["mapping_version"],
                      "enabled_for_creation":bool(block["enabled_for_creation"]),
                      "mapping_status":g["mapping_status"]} for g in groups],
            "unmapped_source_categories":[{"genre":item["genre"],"platform":item["platform"],
                "original_category":item["original_category"],"sample_size":len(item["work_pks"]),"mapping_status":item["mapping_status"],
                "unmapped_reason":item["unmapped_reason"]}
                for item in sorted(unmatched.values(),key=lambda x:(str(x["genre"] or ""),str(x["platform"] or ""),str(x["original_category"] or "")))],
            "source_mapping_summary": rule_summary,
            "source_data_status":source_state["status"],"source_data_error":source_state["reason"]}

def source_category_statistics(channel: str, *, platform: str = "", mapping_status: str = "",
                               identities: set[tuple[str, str, str]] | None = None,
                               path: str | Path = DEFAULT_MAPPING_PATH) -> dict[str, Any]:
    """Read qualified, unique work coverage for platform-scoped raw categories."""
    if channel not in REQUIRED_CHANNELS:
        raise ValueError("invalid channel")
    if platform and platform not in REQUIRED_PLATFORMS:
        raise ValueError("invalid platform")
    valid_statuses = {"mapped", "unmapped_passthrough", "unmapped", "topic_pending"}
    if mapping_status and mapping_status not in valid_statuses:
        raise ValueError("invalid mapping status")
    normalized_identities = ({(genre or None, source_platform, category)
                             for genre, source_platform, category in identities}
                            if identities else None)
    data = load_mapping(path)
    configured: dict[tuple[str, str, str], str] = {}
    for group in data["channels"][channel]["groups"]:
        for source in group["source_categories"]:
            configured[(group["genre"], source["platform"], source["original_category"])] = group["mapping_status"]
    from webapp.content_features import resolve_creation_work_scope
    try:
        eligible = resolve_creation_work_scope(channel, include_ineligible=True)
    except (OSError, ValueError, KeyError) as exc:
        raise SourceCategoryDataError(f"source category data unavailable: {exc}") from exc
    coverage: dict[tuple[str | None, str, str], set[int]] = {}
    eligible_coverage: dict[tuple[str | None, str, str], set[int]] = {}
    for row in eligible:
        key = (row["unified_genre"], row["platform"], row["original_category_value"])
        if key[2]:
            coverage.setdefault(key, set()).add(int(row["work_pk"]))
            if row.get("feature_eligible"):
                eligible_coverage.setdefault(key, set()).add(int(row["work_pk"]))
    all_identities = set(configured) | set(coverage)
    selected = {key for key in all_identities
                if (not platform or key[1] == platform)
                and (not normalized_identities or key in normalized_identities)
                and (not mapping_status or configured.get(key, "topic_pending" if key[0] is None else "unmapped") == mapping_status)}
    rows = []
    for genre, source_platform, category in sorted(selected, key=lambda key:(str(key[0] or ""),key[1],key[2])):
        key = (genre, source_platform, category)
        status = configured.get(key, "topic_pending" if genre is None else "unmapped")
        rows.append({"channel": channel, "genre": genre, "platform": source_platform,
                     "original_category": category, "mapping_status": status,
                     "work_count": len(coverage.get(key, set())),
                     "mapped_work_count": len(eligible_coverage.get(key, set())) if status in {"mapped", "unmapped_passthrough"} else 0,
                     "has_current_sample": bool(coverage.get(key))})
    unique_work_pks = {work_pk for key in selected for work_pk in coverage.get(key, set())}
    mapped_statuses = {"mapped"}
    passthrough_statuses = {"unmapped_passthrough"}
    configured_statuses = mapped_statuses | passthrough_statuses
    unique_mapped_work_pks = {work_pk for key in selected if configured.get(key) in configured_statuses
                              for work_pk in eligible_coverage.get(key, set())}
    selected_rows = [row for row in rows]
    return {"channel": channel, "mapping_version": data["mapping_version"], "categories": rows,
            "category_count": len(rows),
            "mapped_count": sum(row["mapping_status"] == "mapped" for row in selected_rows),
            "passthrough_count": sum(row["mapping_status"] == "unmapped_passthrough" for row in selected_rows),
            "unmapped_count": sum(row["mapping_status"] == "unmapped" for row in selected_rows),
            "topic_pending_count": sum(row["mapping_status"] == "topic_pending" for row in selected_rows),
            "configured_rule_count": sum(row["mapping_status"] in configured_statuses for row in selected_rows),
            "configured_rules_with_current_samples": sum(row["mapping_status"] in configured_statuses and row["has_current_sample"] for row in selected_rows),
            "configured_rules_without_current_samples": sum(row["mapping_status"] in configured_statuses and not row["has_current_sample"] for row in selected_rows),
            "observed_category_count": sum(row["has_current_sample"] for row in selected_rows),
            "unique_work_coverage": len(unique_work_pks),
            "mapped_unique_work_coverage": len(unique_mapped_work_pks)}


class SourceCategoryDataError(RuntimeError):
    """The source classification data could not be read or resolved."""


def _source_groups(data: dict[str, Any], channel: str) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """Index exact source-category rules without normalizing platform identity."""
    index: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for group in data["channels"][channel]["groups"]:
        for source in group["source_categories"]:
            key = (source["platform"], source["original_category"].strip())
            index.setdefault(key, []).append(group)
    return index


def _reconciliation_snapshot_hash(rows: list[dict[str, Any]]) -> str:
    """Fingerprint all latest work classification inputs and states for stale-preview checks."""
    import hashlib
    fields = (
        "work_pk", "platform", "platform_work_id", "gender", "original_category",
        "channel", "channel_status", "channel_source", "appearance_id",
        "normalized_json", "classification_json", "relation_type", "relation_status",
        "classification_source", "classification_evidence", "relation_rule_version",
        "classification_dictionary_version",
    )
    payload = [{key: row.get(key) for key in fields}
               for row in sorted(rows, key=lambda item: int(item.get("work_pk") or 0))]
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def reconcile_automatic_topics(*, db_path: str | Path | None = None, apply: bool = False,
                               expected_snapshot_hash: str | None = None,
                               expected_mapping_hash: str | None = None,
                               conflict_baseline_db: str | Path | None = None,
                               expected_baseline_snapshot_hash: str | None = None) -> dict[str, Any]:
    """Recompute every automatic female topic from the current importer classifier.

    Manual topic/channel results and explicit lock fields are preserved. Raw category,
    tags, description, relationship dimensions, rank records and platform metrics are
    read-only inputs. A unique exact unified mapping may supply a topic only when the
    importer classifier did not produce a valid topic; a unique dictionary topic takes
    precedence over a non-unique fine mapping. No inferred fine category is invented.
    """
    import sqlite3
    import hashlib
    from webapp import classification_data as cd

    path = Path(db_path).resolve() if db_path else Path(cd.DB_PATH).resolve()
    mapping = load_mapping()
    mapping_hash = hashlib.sha256(json.dumps(mapping, ensure_ascii=False, sort_keys=True,
                                              separators=(",", ":")).encode("utf-8")).hexdigest()
    channel = "female"
    source_index = _source_groups(mapping, channel)
    allowed_genres = {group["genre"] for group in mapping["channels"][channel]["groups"]}
    taxonomy = cd.dictionary()
    genre_codes = {item["label"]: item["code"] for item in taxonomy["female"].get("story_type_codes", [])}
    manual_sources = cd.MANUAL_CLASSIFICATION_SOURCES
    lock_keys = {"classification_locked", "classification_lock", "topic_locked", "topic_lock",
                 "female_genre_locked", "female_genre_lock", "unified_category_l2_locked",
                 "unified_subcategory_locked", "mapping_locked"}
    if apply:
        db = sqlite3.connect(path, timeout=30)
    else:
        db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=30)
    db.row_factory = sqlite3.Row
    db.create_function("resolve_work_channel_json", 5, cd._resolve_work_channel_json)
    updates: list[tuple[int, str, str]] = []
    outcomes = {"newly_assigned": 0, "changed": 0, "unchanged": 0,
                "became_pending": 0, "manual_protected_skipped": 0,
                "no_latest_appearance": 0}
    reason_counts: dict[str, int] = {}
    examples: list[dict[str, Any]] = []
    baseline_snapshot_hash: str | None = None
    baseline_classifications: dict[int, dict[str, Any]] = {}
    male_before: list[tuple[int, str]] = []
    relation_before: list[tuple[int, str]] = []
    try:
        if apply:
            db.execute("BEGIN IMMEDIATE")
        latest_rows = db.execute("SELECT * FROM (" + cd._latest_work_classification_sql() + ")").fetchall()
        snapshot_rows = [dict(item) for item in latest_rows]
        snapshot_hash = _reconciliation_snapshot_hash(snapshot_rows)
        if expected_snapshot_hash and snapshot_hash != expected_snapshot_hash:
            raise RuntimeError("database classification snapshot changed since preview; no rows were written")
        if expected_mapping_hash and mapping_hash != expected_mapping_hash:
            raise RuntimeError("active mapping configuration changed since preview; no rows were written")
        if conflict_baseline_db:
            baseline_path = Path(conflict_baseline_db).resolve()
            baseline_db = sqlite3.connect(f"{baseline_path.as_uri()}?mode=ro", uri=True, timeout=30)
            baseline_db.row_factory = sqlite3.Row
            baseline_db.create_function("resolve_work_channel_json", 5, cd._resolve_work_channel_json)
            try:
                baseline_rows = [dict(item) for item in baseline_db.execute(
                    "SELECT * FROM (" + cd._latest_work_classification_sql() + ")").fetchall()]
                baseline_snapshot_hash = _reconciliation_snapshot_hash(baseline_rows)
                if expected_baseline_snapshot_hash and baseline_snapshot_hash != expected_baseline_snapshot_hash:
                    raise RuntimeError("conflict baseline snapshot differs from the reviewed baseline")
                baseline_classifications = {int(item["work_pk"]): item for item in baseline_rows}
            finally:
                baseline_db.close()
        for row in snapshot_rows:
            if row.get("channel") == "male":
                male_before.append((int(row["work_pk"]), row.get("classification_json") or "{}"))
            if row.get("channel") == "female":
                relation_before.append((int(row["work_pk"]), json.dumps({
                    "unified_category_l1": json.loads(row.get("classification_json") or "{}").get("unified_category_l1"),
                    "female_relation": json.loads(row.get("classification_json") or "{}").get("female_relation"),
                    "relation_status": json.loads(row.get("classification_json") or "{}").get("relation_status"),
                    "female_relation_source": json.loads(row.get("classification_json") or "{}").get("female_relation_source"),
                    "female_relation_evidence": json.loads(row.get("classification_json") or "{}").get("female_relation_evidence"),
                }, ensure_ascii=False, sort_keys=True)))
        for dbrow in latest_rows:
            row = dict(dbrow)
            if row.get("channel") != channel:
                continue
            classification = json.loads(row.get("classification_json") or "{}")
            normalized = json.loads(row.get("normalized_json") or "{}")
            locked = any(bool(classification.get(key)) for key in lock_keys)
            if (classification.get("classification_source") in manual_sources
                    or classification.get("female_genre_source") in manual_sources
                    or classification.get("channel_source") == "manual"
                    or row.get("channel_source") == "manual" or locked):
                outcomes["manual_protected_skipped"] += 1
                continue
            appearance_id = row.get("appearance_id")
            if appearance_id is None:
                outcomes["no_latest_appearance"] += 1
                continue

            platform = str(row.get("platform") or "")
            original_category = str(normalized.get("original_category") or normalized.get("category")
                                    or row.get("original_category") or "").strip()
            original_tags = str(normalized.get("original_tags") or normalized.get("tags") or "")
            description = str(normalized.get("original_description") or normalized.get("description") or "")
            board_type = str(normalized.get("board_type") or "")
            board_name = str(normalized.get("board_name") or normalized.get("board") or "")
            classified = cd.classify(
                platform, "女频", original_category, original_tags,
                board_type=board_type, board_name=board_name,
            ) if platform == "jjwxc" else cd.classify(
                platform, "女频", original_category, original_tags, description,
            )
            rule_candidates = source_index.get((platform, original_category), [])
            inferred_genre = str(classified.get("unified_category_l2") or "").strip()
            derivative_priority = classified.get("female_genre_source") == "dictionary_derivative_tag"
            reason = "dictionary_topic"
            selected_genre: str | None = None
            selected_source: str | None = None
            topic_evidence: dict[str, Any] | None = None
            if row.get("channel_status") == "conflict":
                reason = "channel_conflict"
            elif derivative_priority and inferred_genre in allowed_genres:
                selected_genre = inferred_genre
                selected_source = str(classified.get("female_genre_source") or "dictionary_derivative_tag")
                topic_evidence = classified.get("female_genre_evidence")
                reason = "jinjiang_derivative_priority"
            elif inferred_genre in allowed_genres and classified.get("genre_status") == "confirmed":
                selected_genre = inferred_genre
                selected_source = str(classified.get("female_genre_source") or "dictionary_rule")
                topic_evidence = classified.get("female_genre_evidence")
            elif len({str(candidate["genre"]) for candidate in rule_candidates}) == 1 and rule_candidates[0]["genre"] in allowed_genres:
                # Several fine categories may share one certain first-level topic.
                # Preserve that topic while leaving the fine category unresolved.
                selected_genre = str(rule_candidates[0]["genre"])
                selected_source = "unified_mapping_exact_source"
                topic_evidence = {"platform": platform, "original_category": original_category,
                                  "mapping_rule_ids": [item["unified_subcategory_id"] for item in rule_candidates],
                                  "mapping_version": mapping["mapping_version"]}
                reason = "exact_unified_mapping_rule"

            current_old_genre = str(classification.get("unified_category_l2") or "").strip()
            baseline_row = baseline_classifications.get(int(row["work_pk"]))
            baseline_classification = json.loads((baseline_row or {}).get("classification_json") or "{}")
            baseline_old_genre = str(baseline_classification.get("unified_category_l2") or "").strip()
            prior_conflict = classification.get("female_genre_source") == "automatic_rule_conflict_pending"
            prior_evidence = classification.get("female_genre_evidence")
            prior_evidence = prior_evidence if isinstance(prior_evidence, dict) else {}
            conflict_old_topic = (baseline_old_genre or current_old_genre
                                  or str(prior_evidence.get("conflicting_old_automatic_topic") or "").strip())
            conflict_candidate: str | None = None
            if selected_genre and ((baseline_old_genre and baseline_old_genre != selected_genre)
                                   or (not conflict_baseline_db and current_old_genre and current_old_genre != selected_genre)):
                conflict_candidate = selected_genre
            elif prior_conflict:
                conflict_candidate = selected_genre or prior_evidence.get("current_rule_candidate")
            if conflict_candidate:
                reason = "automatic_topic_conflict"
                selected_genre = None

            if selected_genre and row.get("channel_status") != "conflict":
                classified_candidates = classified.get("classification_candidates")
                story_candidates = (classified_candidates.get("story_types", [])
                                    if isinstance(classified_candidates, dict) else [])
                target_candidates = [group for group in rule_candidates if group["genre"] == selected_genre]
                target_group = target_candidates[0] if len(target_candidates) == 1 else None
                classification["unified_category_l2"] = selected_genre
                classification["female_genre"] = genre_codes.get(selected_genre)
                classification["female_genre_code"] = genre_codes.get(selected_genre)
                classification["genre_status"] = "confirmed"
                classification["female_genre_source"] = selected_source or "dictionary_rule"
                classification["female_genre_evidence"] = topic_evidence or {
                    "source_field": "original_category", "original_category": original_category,
                    "rule_version": taxonomy.get("rule_version")}
                current_candidates = classification.get("classification_candidates")
                if not isinstance(current_candidates, dict):
                    current_candidates = {}
                current_candidates["story_types"] = [selected_genre] if reason != "dictionary_topic" else story_candidates
                if not current_candidates["story_types"]:
                    current_candidates["story_types"] = [selected_genre]
                classification["classification_candidates"] = current_candidates
                classification["classification_source"] = "dictionary_rule"
                for key in ("classification_rule_version", "classification_dictionary_version", "dictionary_version"):
                    if classified.get(key):
                        classification[key] = classified[key]
                classification["classification_basis"] = classified.get("classification_basis") or str(topic_evidence)
                classification["classification_evidence"] = classified.get("classification_evidence") or classification["classification_basis"]
                if reason == "exact_unified_mapping_rule":
                    classification["classification_status"] = taxonomy["statuses"]["matched"]
                    classification["classification_state"] = "confirmed"
                    classification["rule_id"] = f"{taxonomy.get('rule_version')}.unified_mapping_exact_source.{target_group['unified_subcategory_id']}" if target_group else f"{taxonomy.get('rule_version')}.unified_mapping_exact_source.topic"
                    classification["classification_basis"] = f"Exact active unified mapping rule selected {selected_genre} from platform/category identity; mapping version {mapping['mapping_version']}."
                    classification["classification_evidence"] = classification["classification_basis"]
                elif classified.get("classification_status"):
                    classification["classification_status"] = classified["classification_status"]
                    classification["classification_state"] = classified.get("classification_state", "confirmed")
                    classification["rule_id"] = classified.get("rule_id")
                classification["unified_subcategory_id"] = target_group["unified_subcategory_id"] if target_group else None
                classification["unified_subcategory"] = target_group["display_name"] if target_group else None
                classification["unified_subcategory_mapping_status"] = target_group["mapping_status"] if target_group else None
                classification["unified_subcategory_mapping_version"] = mapping["mapping_version"] if target_group else None
                if not target_group:
                    reason_counts["topic_confirmed_subcategory_pending"] = reason_counts.get("topic_confirmed_subcategory_pending", 0) + 1
            else:
                classification["unified_category_l2"] = None
                classification["female_genre"] = None
                classification["female_genre_code"] = None
                classification["genre_status"] = "pending_review" if reason == "channel_conflict" else (
                    "ambiguous" if classified.get("genre_status") == "ambiguous" or len(rule_candidates) > 1 else "pending_review")
                classification["female_genre_source"] = "dictionary_channel_conflict_pending" if reason == "channel_conflict" else (
                    "automatic_rule_conflict_pending" if reason == "automatic_topic_conflict" else
                    str(classified.get("female_genre_source") or "dictionary_no_unique_topic"))
                classification["female_genre_evidence"] = {
                    "reason": reason,
                    "original_category": original_category,
                    "original_tags": original_tags,
                    "board_type": board_type,
                    "board_name": board_name,
                    "dictionary_topic": inferred_genre or None,
                    "conflicting_old_automatic_topic": conflict_old_topic or None,
                    "current_rule_candidate": conflict_candidate,
                    "dictionary_genre_status": classified.get("genre_status"),
                    "exact_mapping_candidates": [g["unified_subcategory_id"] for g in rule_candidates],
                    "mapping_version": mapping["mapping_version"],
                }
                current_candidates = classification.get("classification_candidates")
                if not isinstance(current_candidates, dict):
                    current_candidates = {}
                computed = classified.get("classification_candidates")
                current_candidates["story_types"] = (computed.get("story_types", [])
                                                       if isinstance(computed, dict) else [])
                if conflict_candidate and conflict_candidate not in current_candidates["story_types"]:
                    current_candidates["story_types"] = [*current_candidates["story_types"], conflict_candidate]
                classification["classification_candidates"] = current_candidates
                classification["classification_source"] = "dictionary_rule"
                classification["classification_status"] = taxonomy["statuses"]["manual_review"]
                classification["classification_state"] = "pending_review"
                classification["classification_basis"] = (
                    "No unique female topic can be assigned from the current importer classifier and exact active mapping rules; manual review is required."
                    if reason != "channel_conflict" else
                    "The work has conflicting channel evidence; automatic female topic assignment is withheld for review.")
                if reason == "automatic_topic_conflict":
                    classification["classification_basis"] = (
                        "The preexisting automatic topic conflicts with the current rule candidate; the candidate is retained for review without claiming a matched topic.")
                classification["classification_evidence"] = classification["classification_basis"]
                classification["rule_id"] = classified.get("rule_id")
                for key in ("classification_rule_version", "classification_dictionary_version", "dictionary_version"):
                    if classified.get(key):
                        classification[key] = classified[key]

            # Clear stale automatic links, or store only a unique exact current link.
            target_group = None
            if selected_genre and row.get("channel_status") != "conflict":
                candidates_for_genre = [group for group in rule_candidates if group["genre"] == selected_genre]
                target_group = candidates_for_genre[0] if len(candidates_for_genre) == 1 else None
            if target_group:
                wanted = {
                    "unified_subcategory_id": target_group["unified_subcategory_id"],
                    "unified_subcategory": target_group["display_name"],
                    "unified_subcategory_mapping_status": target_group["mapping_status"],
                    "unified_subcategory_mapping_version": mapping["mapping_version"],
                }
                changed_link = any(classification.get(key) != value for key, value in wanted.items())
                if changed_link:
                    classification.update(wanted)
            else:
                for key in ("unified_subcategory_id", "unified_subcategory",
                            "unified_subcategory_mapping_status", "unified_subcategory_mapping_version"):
                    classification.pop(key, None)

            serialized = json.dumps(classification, ensure_ascii=False, separators=(",", ":"))
            before = row.get("classification_json") or "{}"
            if serialized != before:
                updates.append((int(row["appearance_id"]), before, serialized))
            old_genre = str(json.loads(before).get("unified_category_l2") or "").strip()
            new_genre = str(classification.get("unified_category_l2") or "").strip()
            if old_genre and not new_genre:
                outcomes["became_pending"] += 1
                transition = "became_pending"
            elif not old_genre and new_genre:
                outcomes["newly_assigned"] += 1
                transition = "newly_assigned"
            elif old_genre != new_genre:
                outcomes["changed"] += 1
                transition = "changed"
            else:
                outcomes["unchanged"] += 1
                transition = "unchanged"
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
            if transition != "unchanged" and len(examples) < 100:
                examples.append({"transition": transition, "reason": reason,
                                 "work_pk": row["work_pk"], "platform": platform,
                                 "platform_work_id": row["platform_work_id"], "title": row.get("title"),
                                 "original_category": original_category, "original_tags": original_tags,
                                 "board_type": board_type, "board_name": board_name,
                                 "old_topic": old_genre or None, "new_topic": new_genre or None,
                                 "previous_topic_before_reconciliation": baseline_old_genre or None,
                                 "current_rule_candidate": conflict_candidate,
                                 "old_topic_source": json.loads(before).get("female_genre_source"),
                                 "new_topic_source": classification.get("female_genre_source"),
                                 "genre_status": classification.get("genre_status"),
                                 "unified_subcategory_id": classification.get("unified_subcategory_id"),
                                 "classification_basis": classification.get("classification_basis")})
        if apply:
            for appearance_id, before, after in updates:
                cursor = db.execute("UPDATE appearances SET classification_json=? WHERE appearance_id=? AND classification_json=?",
                                    (after, appearance_id, before))
                if cursor.rowcount != 1:
                    raise RuntimeError(f"latest appearance changed concurrently: {appearance_id}")
        male_after = [(int(item["work_pk"]), item.get("classification_json") or "{}")
                      for item in (dict(raw_item) for raw_item in db.execute("SELECT * FROM (" + cd._latest_work_classification_sql() + ")"))
                      if item["channel"] == "male"] if apply else male_before
        if male_after != male_before:
            raise RuntimeError("male classification rows changed during female topic reconciliation")
        relation_after = []
        for raw_item in db.execute("SELECT * FROM (" + cd._latest_work_classification_sql() + ")"):
            item = dict(raw_item)
            if item["channel"] != "female":
                continue
            cls = json.loads(item.get("classification_json") or "{}")
            relation_after.append((int(item["work_pk"]), json.dumps({
                "unified_category_l1": cls.get("unified_category_l1"),
                "female_relation": cls.get("female_relation"),
                "relation_status": cls.get("relation_status"),
                "female_relation_source": cls.get("female_relation_source"),
                "female_relation_evidence": cls.get("female_relation_evidence"),
            }, ensure_ascii=False, sort_keys=True)))
        if relation_after != relation_before:
            raise RuntimeError("female relationship dimensions changed during female topic reconciliation")
        if apply:
            db.commit()
    except Exception:
        if apply:
            db.rollback()
        raise
    finally:
        db.close()
    female_rows = [r for r in snapshot_rows if r.get("channel") == channel]
    outcomes["appearance_updates"] = len(updates)
    after_by_id = {appearance_id: json.loads(after) for appearance_id, _, after in updates}
    outcomes["pending_after_recompute"] = sum(1 for item in female_rows
        if item.get("appearance_id") is not None
        and ((after_by_id.get(int(item["appearance_id"])) or json.loads(item.get("classification_json") or "{}"))
             .get("genre_status") in {"pending_review", "ambiguous"}
             or not (after_by_id.get(int(item["appearance_id"])) or json.loads(item.get("classification_json") or "{}"))
             .get("unified_category_l2")))
    outcomes["topic_assigned"] = outcomes["newly_assigned"]
    return {"database": str(path), "mapping_version": mapping["mapping_version"],
            "mapping_hash": mapping_hash, "source_snapshot_hash": snapshot_hash,
            "conflict_baseline_snapshot_hash": baseline_snapshot_hash,
            "mode": "apply" if apply else "dry_run",
            "transaction_committed": bool(apply),
            "scanned_female_work_count": len(female_rows),
            "candidate_appearance_updates": len(updates), "topic_transitions": outcomes,
            "counts": {"topic_assigned": outcomes["newly_assigned"],
                       "topic_changed": outcomes["changed"],
                       "became_pending": outcomes["became_pending"],
                       "unchanged": outcomes["unchanged"],
                       "manual_protected_skipped": outcomes["manual_protected_skipped"]},
            "reason_counts": reason_counts, "examples": examples}

def resolve_subcategory(channel: str, genre: str, unified_subcategory_id: str, *, path: str | Path = DEFAULT_MAPPING_PATH) -> dict[str, Any]:
    if channel not in REQUIRED_CHANNELS:
        raise ValueError("invalid channel")
    data=load_mapping(path); block=data["channels"][channel]
    match=next((g for g in block["groups"] if g["genre"]==genre and g["unified_subcategory_id"]==unified_subcategory_id),None)
    if not match:
        raise LookupError("unified subcategory not found in selected channel and genre")
    return {"channel":channel,"genre":genre,"unified_subcategory_id":unified_subcategory_id,
            "display_name":match["display_name"],"mapping_version":data["mapping_version"],
            "enabled_for_creation":bool(block["enabled_for_creation"]),"mapping_status":match["mapping_status"],
            "source_categories":[dict(x) for x in match["source_categories"]]}


def validate_mapping_sources_against_scope(data: dict[str, Any] | None = None) -> None:
    """Fail closed if a configured source pair is absent from the shared resolver."""
    if data is None:
        data = load_mapping()
    from webapp.content_features import resolve_creation_work_scope
    for channel, block in data["channels"].items():
        actual = {(row["unified_genre"], row["platform"], row["original_category_value"])
                  for row in resolve_creation_work_scope(channel, include_ineligible=True)}
        for group in block["groups"]:
            for source in group["source_categories"]:
                key = (group["genre"], source["platform"], source["original_category"])
                if key not in actual:
                    raise MappingConfigurationError(
                        f"configured source identity is absent from current {channel} scope: {key!r}"
                    )


def resolve_mapped_creation_scope(channel: str, genre: str, unified_subcategory_id: str,
                                 *, path: str | Path = DEFAULT_MAPPING_PATH) -> dict[str, Any]:
    """Resolve configured source pairs through the shared channel Scope Resolver."""
    resolved = resolve_subcategory(channel, genre, unified_subcategory_id, path=path)
    if not resolved["enabled_for_creation"]:
        raise PermissionError("creation is disabled for this channel")
    from webapp.content_features import resolve_creation_work_scope
    source_pairs = {(x["platform"], x["original_category"]) for x in resolved["source_categories"]}
    rows = resolve_creation_work_scope(channel, genre=genre)
    works = [row for row in rows if row["feature_eligible"] and
             (row["platform"], row["original_category_value"]) in source_pairs]
    unique = {int(row["work_pk"]): row for row in works}
    resolved["works"] = list(unique.values())
    resolved["sample_size"] = len(unique)
    return resolved
