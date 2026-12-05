import hashlib
import sqlite3
import tempfile
import unittest
import os
import pytest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from analysis import standard_feature_analytics as analytics
from webapp.classification_data import DB_PATH


def snapshot_fixture():
    works = {
        str(i): {"work_pk": str(i), "channel": "男频", "genre": "都市" if i <= 3 else "玄幻", "title": f"w{i}", "platform": "test"}
        for i in range(1, 7)
    }
    concepts = {
        "a": {"standard_concept_id": "a", "concept_name": "甲", "dimension": "主角人设", "source_dictionary": "a.docx"},
        "b": {"standard_concept_id": "b", "concept_name": "乙", "dimension": "核心设定", "source_dictionary": "b.docx"},
        "c": {"standard_concept_id": "c", "concept_name": "丙", "dimension": "剧情模式", "source_dictionary": "c.docx"},
        "d": {"standard_concept_id": "d", "concept_name": "丁", "dimension": "人物关系", "source_dictionary": "d.docx"},
    }
    pairs = {
        1: ("a", "b", "c"), 2: ("a", "b"), 3: ("a", "b", "c"),
        4: ("a", "c"), 5: ("b", "c"), 6: (),
    }
    relations = [{"work_pk": str(pk), "standard_concept_id": cid, "judgment_status": "pending"}
                 for pk, ids in pairs.items() for cid in ids]
    # Add status cases that must never leak into the selected statistics.
    relations.extend([
        {"work_pk": "1", "standard_concept_id": "d", "judgment_status": "rejected"},
        {"work_pk": "2", "standard_concept_id": "d", "judgment_status": "approved"},
    ])
    return {"works": works, "concepts": concepts, "relations": relations, "source": "fixture"}


class StandardFeatureAnalyticsTests(unittest.TestCase):
    def test_work_dedup_denominators_and_approval_modes(self):
        snap = snapshot_fixture()
        # A duplicate pending edge must not double count the same work/concept.
        snap["relations"].append(dict(snap["relations"][0]))
        trial = analytics.feature_ranking(snap, mode="trial", limit=None)
        by_id = {r["standard_concept_id"]: r for r in trial}
        self.assertEqual(by_id["a"]["covered_work_count"], 4)
        self.assertEqual(by_id["a"]["sample_work_denominator"], 6)
        self.assertEqual(by_id["a"]["sample_coverage_rate"], round(4 / 6, 6))
        self.assertEqual(by_id["a"]["feature_bearing_work_denominator"], 5)
        self.assertEqual(by_id["a"]["feature_bearing_coverage_rate"], 0.8)
        self.assertEqual(by_id["d"]["covered_work_count"], 1)  # approved only; rejected excluded
        formal = {r["standard_concept_id"]: r for r in analytics.feature_ranking(snap, mode="formal", limit=None)}
        self.assertEqual(formal["a"]["covered_work_count"], 0)
        self.assertEqual(formal["a"]["feature_bearing_coverage_rate"], 0.0)

    def test_pair_and_triple_support_jaccard_and_conditional_metrics(self):
        snap = snapshot_fixture()
        pairs = analytics.feature_combinations(snap, size=2, min_work_count=3, limit=None)
        ab = next(row for row in pairs if row["standard_concept_ids"] == "a|b")
        self.assertEqual(ab["covered_work_count"], 3)
        self.assertEqual(ab["jaccard_similarity"], 0.6)  # |A∩B| / |A∪B| = 3/5
        self.assertEqual(ab["conditional_b_given_a"], 0.75)
        self.assertEqual(ab["conditional_a_given_b"], 0.75)
        triples = analytics.feature_combinations(snap, size=3, min_work_count=2, limit=None)
        abc = next(row for row in triples if row["standard_concept_ids"] == "a|b|c")
        self.assertEqual(abc["covered_work_count"], 2)
        self.assertEqual(abc["conditional_cooccurrence_ratio"], 0.5)
        only_core_setting = analytics.feature_combinations(snap, size=2, dimensions={"核心设定"}, min_work_count=1, limit=None)
        self.assertEqual(only_core_setting, [])

    def test_genre_comparison_and_six_dimensions_include_empty_sample_work(self):
        snap = snapshot_fixture()
        rows = analytics.genre_comparison(snap, mode="trial", min_genre_work_count=4)
        urban_a = next(r for r in rows if r["genre"] == "都市" and r["standard_concept_id"] == "a")
        fantasy_a = next(r for r in rows if r["genre"] == "玄幻" and r["standard_concept_id"] == "a")
        self.assertEqual((urban_a["genre_work_count"], urban_a["covered_work_count"]), (3, 3))
        self.assertTrue(urban_a["low_sample"])
        self.assertEqual((fantasy_a["genre_work_count"], fantasy_a["covered_work_count"]), (3, 1))
        stats = analytics.dimension_statistics(snap, mode="trial")
        self.assertEqual([r["dimension"] for r in stats], list(analytics.DIMENSIONS))
        setting = next(r for r in stats if r["dimension"] == "核心设定")
        self.assertEqual(setting["standard_concept_count"], 1)
        self.assertEqual(setting["average_features_per_sample_work"], round(4 / 6, 6))
        self.assertEqual(len(stats), 6)

    def test_channel_without_sample_and_api_surface(self):
        snap = snapshot_fixture()
        self.assertEqual(analytics.overview(snap, channel="女频", mode="trial")["sample_work_count"], 0)
        app = FastAPI()
        app.include_router(analytics.router)
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "no_standard_schema.sqlite3"
            sqlite3.connect(db_path).close()
            with patch.object(analytics, "DB_PATH", db_path):
                client = TestClient(app)
                overview = client.get("/api/v1/analysis/standard-features/overview", params={"channel": "女频", "mode": "trial"})
                self.assertEqual(overview.status_code, 200)
                self.assertEqual(overview.json()["sample_work_count"], 0)
                bad = client.get("/api/v1/analysis/standard-features/combinations", params={"mode": "trial", "size": 4})
                self.assertEqual(bad.status_code, 422)
                ranking = client.get("/api/v1/analysis/standard-features/ranking", params={"mode": "formal", "limit": "10"})
                self.assertEqual(ranking.status_code, 200)
                self.assertIn("meta", ranking.json())
                for route in ("overview", "ranking", "combinations", "genre-comparison", "dimensions"):
                    response = client.get(f"/api/v1/analysis/standard-features/{route}", params={"mode": "trial"})
                    self.assertEqual(response.status_code, 200, route)
                formal = client.get("/api/v1/analysis/standard-features/overview")
                self.assertEqual(formal.json()["feature_relation_count"], 0)
                rejected_channel = client.get("/api/v1/analysis/standard-features/genre-comparison", params={"channel": "女频", "mode": "trial"})
                self.assertEqual(rejected_channel.status_code, 422)

    def test_same_name_concepts_keep_independent_ids_and_dimension_filter(self):
        snap = snapshot_fixture()
        snap["concepts"]["same-a"] = {"standard_concept_id": "same-a", "concept_name": "同名", "dimension": "核心设定", "source_dictionary": "one.docx"}
        snap["concepts"]["same-b"] = {"standard_concept_id": "same-b", "concept_name": "同名", "dimension": "情绪卖点", "source_dictionary": "two.docx"}
        snap["relations"].extend([
            {"work_pk": "1", "standard_concept_id": "same-a", "judgment_status": "pending"},
            {"work_pk": "2", "standard_concept_id": "same-b", "judgment_status": "pending"},
        ])
        ranking = analytics.feature_ranking(snap, mode="trial", limit=None)
        same = [row for row in ranking if row["standard_concept"] == "同名"]
        self.assertEqual({row["standard_concept_id"] for row in same}, {"same-a", "same-b"})
        setting = analytics.feature_ranking(snap, mode="trial", dimension="核心设定", limit=None)
        self.assertNotIn("same-b", {row["standard_concept_id"] for row in setting})

    def test_known_semantic_overlap_is_flagged_without_changing_raw_counts(self):
        snap = snapshot_fixture()
        a = "word_0129d39762dada"
        b = "word_224d810dd85c6c"
        snap["concepts"][a] = {"standard_concept_id": a, "concept_name": "穿越者/转生者", "dimension": "主角人设", "source_dictionary": "a.docx"}
        snap["concepts"][b] = {"standard_concept_id": b, "concept_name": "穿越/转生", "dimension": "核心设定", "source_dictionary": "b.docx"}
        snap["relations"].extend([{"work_pk": str(pk), "standard_concept_id": cid, "judgment_status": "pending"}
                                  for pk in (1, 2, 3) for cid in (a, b)])
        row = next(item for item in analytics.feature_combinations(snap, mode="trial", size=2, min_work_count=3, limit=None)
                   if set(item["standard_concept_ids"].split("|")) == {a, b})
        self.assertEqual(row["covered_work_count"], 3)
        self.assertEqual(row["semantic_similarity_review"], "review_candidate")
        self.assertIn("人工", row["semantic_similarity_note"])

    @pytest.mark.local_snapshot
    def test_missing_schema_never_uses_csv_at_runtime_but_exports_still_work(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "without_standard_schema.sqlite3"
            sqlite3.connect(path).close()
            with self.assertRaises(analytics.StandardFeatureSchemaUnavailable):
                analytics.load_sqlite_snapshot(path, mode="trial")
            with patch.object(analytics, "DB_PATH", path):
                runtime = analytics._snapshot("trial")

            source_value = os.environ.get("NOVELSCOPE_TEST_STANDARD_FEATURE_SNAPSHOT")
            if not source_value:
                self.skipTest("set NOVELSCOPE_TEST_STANDARD_FEATURE_SNAPSHOT to an external test snapshot")
            source_path = Path(source_value).expanduser().resolve()
            project_root = Path(__file__).resolve().parents[1]
            try:
                source_path.relative_to(project_root)
            except ValueError:
                pass
            else:
                self.fail("test snapshot must be outside the project tree")
            if not source_path.is_file():
                self.skipTest("external standard-feature test snapshot is unavailable")
            source = sqlite3.connect(f"file:{source_path.as_posix()}?mode=ro", uri=True)
            target_path = Path(temp) / "retained_phase6_snapshot.sqlite3"
            target = sqlite3.connect(target_path)
            try:
                source.backup(target)
                target.commit()
            finally:
                target.close()
                source.close()
            snap = analytics.load_sqlite_snapshot(target_path, mode="trial")
        self.assertEqual(snap["source"], "standard_feature_sqlite")
        self.assertEqual(len(snap["works"]), 200)
        self.assertEqual(len(snap["relations"]), 425)
        self.assertEqual(runtime["source"], "standard_feature_schema_not_migrated")
        self.assertEqual(runtime["relations"], [])

    def test_isolated_sqlite_reader_filters_status_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "isolated.sqlite3"
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE works(work_pk INTEGER PRIMARY KEY, platform TEXT, platform_work_id TEXT, gender TEXT, original_category TEXT, title TEXT);
                CREATE TABLE appearances(appearance_id INTEGER PRIMARY KEY, platform TEXT, normalized_json TEXT, classification_json TEXT);
                CREATE TABLE standard_feature_concepts(standard_concept_id TEXT PRIMARY KEY, concept_name TEXT, dimension TEXT, source_dictionary TEXT);
                CREATE TABLE standard_feature_relations(work_pk INTEGER, standard_concept_id TEXT, judgment_status TEXT);
                CREATE TABLE standard_feature_import_batches(batch_id TEXT PRIMARY KEY, status TEXT);
                CREATE TABLE standard_feature_batch_works(batch_id TEXT, work_pk INTEGER);
                INSERT INTO works VALUES(1,'p','w1','男频','平台原分类','样本');
                INSERT INTO appearances VALUES(1,'p','{"work_id":"w1"}','{"unified_category_l1":"都市","classification_status":"confirmed"}');
                INSERT INTO standard_feature_import_batches VALUES('b','complete');
                INSERT INTO standard_feature_batch_works VALUES('b',1);
                INSERT INTO standard_feature_concepts VALUES('x','概念X','主角人设','x.docx');
                INSERT INTO standard_feature_relations VALUES(1,'x','pending');
                INSERT INTO standard_feature_relations VALUES(1,'x','pending');
                INSERT INTO standard_feature_relations VALUES(1,'x','rejected');
            """)
            db.commit()
            db.close()
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            trial = analytics.load_sqlite_snapshot(path, mode="trial")
            formal = analytics.load_sqlite_snapshot(path, mode="formal")
            after = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(before, after)
            self.assertEqual(trial["works"]["1"]["channel"], "男频")
            self.assertEqual(trial["works"]["1"]["genre"], "都市")
            self.assertEqual(len(trial["relations"]), 3)  # snapshot retains raw states; _scope filters/counts them
            trial_overview=analytics.overview(trial, channel="男频", mode="trial")
            self.assertEqual(trial_overview["feature_relation_count"], 1)
            self.assertEqual(trial_overview["excluded_auto_quality_status_counts"], {"human_rejected":1})
            self.assertEqual(analytics.feature_ranking(trial, channel="男频", mode="trial", limit=None)[0]["covered_work_count"], 1)
            self.assertEqual(analytics.overview(formal, channel="男频", mode="formal")["feature_relation_count"], 0)

    def test_routes_are_registered_on_application(self):
        from webapp.app import app
        paths = set(app.openapi()["paths"])
        self.assertTrue({
            "/api/v1/analysis/standard-features/overview",
            "/api/v1/analysis/standard-features/ranking",
            "/api/v1/analysis/standard-features/combinations",
            "/api/v1/analysis/standard-features/genre-comparison",
            "/api/v1/analysis/standard-features/dimensions",
        }.issubset(paths))

    def test_api_reads_migrated_isolated_sqlite_not_csv(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "migrated.sqlite3"
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE works(work_pk INTEGER PRIMARY KEY, channel TEXT, unified_genre TEXT, title TEXT, platform TEXT);
                CREATE TABLE standard_feature_concepts(standard_concept_id TEXT PRIMARY KEY, concept_name TEXT, dimension TEXT, source_dictionary TEXT);
                CREATE TABLE standard_feature_relations(work_pk INTEGER, standard_concept_id TEXT, judgment_status TEXT);
                CREATE TABLE standard_feature_import_batches(batch_id TEXT PRIMARY KEY, status TEXT);
                CREATE TABLE standard_feature_batch_works(batch_id TEXT, work_pk INTEGER);
                INSERT INTO works VALUES(1,'男频','都市','w1','p');
                INSERT INTO works VALUES(2,'男频','都市','w2','p');
                INSERT INTO works VALUES(3,'男频','玄幻','w3','p');
                INSERT INTO standard_feature_import_batches VALUES('b','complete');
                INSERT INTO standard_feature_batch_works VALUES('b',1);
                INSERT INTO standard_feature_batch_works VALUES('b',2);
                INSERT INTO standard_feature_batch_works VALUES('b',3);
                INSERT INTO standard_feature_concepts VALUES('a','甲','主角人设','a.docx');
                INSERT INTO standard_feature_concepts VALUES('b','乙','核心设定','b.docx');
                INSERT INTO standard_feature_relations VALUES(1,'a','pending');
                INSERT INTO standard_feature_relations VALUES(1,'b','pending');
                INSERT INTO standard_feature_relations VALUES(2,'a','pending');
                INSERT INTO standard_feature_relations VALUES(2,'b','pending');
                INSERT INTO standard_feature_relations VALUES(3,'a','pending');
                INSERT INTO standard_feature_relations VALUES(3,'b','pending');
            """)
            db.commit()
            db.close()
            app = FastAPI()
            app.include_router(analytics.router)
            with patch.object(analytics, "DB_PATH", path):
                client = TestClient(app)
                trial = client.get("/api/v1/analysis/standard-features/overview", params={"mode": "trial", "channel": "男频"}).json()
                formal = client.get("/api/v1/analysis/standard-features/overview", params={"mode": "formal", "channel": "男频"}).json()
                pairs = client.get("/api/v1/analysis/standard-features/combinations", params={"mode": "trial", "size": 2, "min_work_count": 3}).json()["items"]
                urban = client.get("/api/v1/analysis/standard-features/genre-comparison", params=[("mode", "trial"), ("genre", "都市")]).json()["items"]
            self.assertEqual(trial["source"], "standard_feature_sqlite")
            self.assertEqual(trial["sample_work_count"], 3)
            self.assertEqual(trial["feature_relation_count"], 6)
            self.assertEqual(formal["feature_relation_count"], 0)
            self.assertEqual(len(pairs), 1)
            self.assertEqual(pairs[0]["covered_work_count"], 3)
            self.assertEqual({row["genre"] for row in urban}, {"都市"})

    def test_auto_quality_modes_and_all_five_apis(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "auto_quality.sqlite3"
            db = sqlite3.connect(path)
            db.executescript("""
                CREATE TABLE works(work_pk INTEGER PRIMARY KEY, channel TEXT, unified_genre TEXT, title TEXT, platform TEXT);
                CREATE TABLE standard_feature_concepts(standard_concept_id TEXT PRIMARY KEY, concept_name TEXT, dimension TEXT, source_dictionary TEXT);
                CREATE TABLE standard_feature_relations(work_pk INTEGER, standard_concept_id TEXT, judgment_status TEXT, auto_quality_status TEXT, auto_quality_reason TEXT);
                CREATE TABLE standard_feature_import_batches(batch_id TEXT PRIMARY KEY, status TEXT);
                CREATE TABLE standard_feature_batch_works(batch_id TEXT, work_pk INTEGER);
                INSERT INTO standard_feature_import_batches VALUES('b','complete');
                INSERT INTO standard_feature_concepts VALUES('a','甲','主角人设','a.docx');
                INSERT INTO standard_feature_concepts VALUES('b','乙','核心设定','b.docx');
                INSERT INTO works VALUES(1,'男频','都市','w1','p');
                INSERT INTO works VALUES(2,'男频','都市','w2','p');
                INSERT INTO works VALUES(3,'男频','都市','w3','p');
                INSERT INTO works VALUES(4,'男频','都市','w4','p');
                INSERT INTO works VALUES(5,'男频','都市','w5','p');
                INSERT INTO works VALUES(6,'男频','都市','w6','p');
                INSERT INTO standard_feature_batch_works SELECT 'b',work_pk FROM works;
                INSERT INTO standard_feature_relations VALUES(1,'a','pending','auto_accepted','exact');
                INSERT INTO standard_feature_relations VALUES(1,'b','pending','auto_accepted','exact');
                INSERT INTO standard_feature_relations VALUES(2,'a','pending','auto_uncertain','weak');
                INSERT INTO standard_feature_relations VALUES(2,'b','pending','auto_accepted','exact');
                INSERT INTO standard_feature_relations VALUES(3,'a','pending','rejected','bad');
                INSERT INTO standard_feature_relations VALUES(3,'b','pending','auto_accepted','exact');
                INSERT INTO standard_feature_relations VALUES(4,'a','rejected','auto_accepted','manual reject wins');
                INSERT INTO standard_feature_relations VALUES(4,'b','pending','auto_accepted','exact');
                INSERT INTO standard_feature_relations VALUES(5,'a','pending',NULL,'');
                INSERT INTO standard_feature_relations VALUES(5,'b','pending',NULL,'');
                INSERT INTO standard_feature_relations VALUES(6,'a','approved',NULL,'');
                INSERT INTO standard_feature_relations VALUES(6,'b','approved',NULL,'');
            """)
            db.commit(); db.close()
            app = FastAPI(); app.include_router(analytics.router)
            with patch.object(analytics, "DB_PATH", path):
                client=TestClient(app); base="/api/v1/analysis/standard-features"
                formal=client.get(f"{base}/overview",params={"mode":"formal","channel":"男频"}).json()
                trial=client.get(f"{base}/overview",params={"mode":"trial","channel":"男频"}).json()
                ranking=client.get(f"{base}/ranking",params={"mode":"trial","channel":"男频","limit":"all"}).json()["items"]
                combinations=client.get(f"{base}/combinations",params={"mode":"trial","channel":"男频","size":2,"min_work_count":1}).json()["items"]
                genres=client.get(f"{base}/genre-comparison",params={"mode":"trial","channel":"男频","min_genre_work_count":1}).json()["items"]
                dimensions=client.get(f"{base}/dimensions",params={"mode":"trial","channel":"男频"}).json()["items"]
            self.assertEqual(formal["feature_relation_count"],7)
            self.assertEqual(formal["auto_quality_status_counts"],{"auto_accepted":5,"legacy_approved":2})
            self.assertEqual(trial["feature_relation_count"],10)
            self.assertEqual(trial["auto_quality_status_counts"],{"auto_accepted":5,"auto_uncertain":1,"legacy_pending":2,"legacy_approved":2})
            self.assertEqual(trial["excluded_auto_quality_status_counts"],{"rejected":1,"human_rejected":1})
            self.assertEqual(next(x for x in ranking if x["standard_concept_id"]=="a")["auto_quality_status_counts"],
                             {"auto_accepted":1,"auto_uncertain":1,"legacy_pending":1,"legacy_approved":1})
            pair=next(x for x in combinations if x["standard_concept_ids"]=="a|b")
            self.assertEqual(pair["covered_work_count"],4)
            self.assertEqual(pair["auto_uncertain_work_count"],1)
            self.assertEqual({x["genre"] for x in genres},{"都市"})
            self.assertTrue(all("auto_quality_status_counts" in x for x in genres))
            self.assertTrue(all("auto_quality_status_counts" in x for x in dimensions))


if __name__ == "__main__":
    unittest.main()
