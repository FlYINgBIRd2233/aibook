import tempfile
import unittest
from pathlib import Path

from analysis.female_relation import (classify, connect, deterministic, initialize_schema,
                                      query_results, relation_summary, summarize_relation_types)


class FemaleRelationTests(unittest.TestCase):
    def test_connect_and_queries_do_not_initialize_or_write_schema(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "db.sqlite3"
            db = connect(path)
            try:
                self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [])
            finally:
                db.close()
            self.assertTrue(path.exists())
            for query in (query_results, relation_summary):
                db = connect(path)
                try:
                    db.execute("PRAGMA query_only=ON")
                    with self.assertRaises(Exception):
                        if query is query_results:
                            db.execute("SELECT * FROM female_relation_results").fetchall()
                        else:
                            db.execute("SELECT relation_type FROM female_relation_results").fetchall()
                finally:
                    db.close()
            db = connect(path)
            try:
                self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [])
            finally:
                db.close()

    def test_explicit_schema_initialization_and_read_queries(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "db.sqlite3"
            initialize_schema(path)
            db = connect(path)
            try:
                before = db.execute("SELECT * FROM female_relation_results").fetchall()
                schema = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='female_relation_results'").fetchone()[0]
                trace = []
                db.set_trace_callback(trace.append)
                db.execute("SELECT * FROM female_relation_results ORDER BY result_id DESC LIMIT 10 OFFSET 0").fetchall()
                db.execute("SELECT relation_type FROM female_relation_results").fetchall()
                db.set_trace_callback(None)
                self.assertEqual(before, [])
                self.assertFalse(any(any(token in sql.upper() for token in ("INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "COMMIT")) for sql in trace))
                self.assertIn("work_id TEXT NOT NULL", schema)
            finally:
                db.close()
            self.assertEqual(query_results(db_path=path), [])
            self.assertEqual(relation_summary(db_path=path)["true_relation_counts"]["unknown"], 0)

    def test_read_queries_enable_sqlite_query_only_mode(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "db.sqlite3"
            initialize_schema(path)
            # Use SQLite's authorizer to confirm query functions request no write operation.
            import sqlite3
            db = connect(path)
            try:
                actions = []
                write_actions = {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
                                 sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_INDEX,
                                 sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_TRANSACTION}
                db.set_authorizer(lambda action, *_: actions.append(action) or sqlite3.SQLITE_OK)
                db.execute("PRAGMA query_only=ON")
                db.execute("SELECT * FROM female_relation_results").fetchall()
                self.assertFalse(write_actions.intersection(actions))
            finally:
                db.close()

    def test_formal_jinjiang_category_is_deterministic_without_ai(self):
        with tempfile.TemporaryDirectory() as td:
            calls = []
            def ai(**kwargs):
                calls.append(kwargs)
                raise AssertionError("AI must not be called for a formal Jinjiang category")
            result = classify(work_id="formal-map", platform="jjwxc", category="原创-古代穿越-近代现代-爱情",
                              description="简介内容", ai=ai, db_path=Path(td)/"db.sqlite3")
            self.assertEqual(result["relation_type"], "romance")
            self.assertEqual(result["status"], "confirmed")
            self.assertEqual(calls, [])

    def test_explicit_labels_only(self):
        self.assertEqual(deterministic("现代", ["女性主角", "男主"], "fanqie")["relation_type"], "unknown")
        self.assertEqual(deterministic("年代", ["连载中", "现代言情"], "fanqie")["relation_type"], "romance")
        self.assertEqual(deterministic("", ["幻想言情"], "fanqie")["relation_type"], "romance")
        self.assertEqual(deterministic("", ["纯爱"], "fanqie")["relation_type"], "danmei")
        self.assertEqual(deterministic("", ["百合"], "fanqie")["relation_type"], "baihe")
        self.assertEqual(deterministic("", ["无CP"], "fanqie")["relation_type"], "no_cp")
        self.assertEqual(deterministic("原创-言情-近代现代-爱情", "", "jjwxc")["relation_type"], "romance")
        for category in ("古代言情", "现代言情", "古代穿越", "幻想", "现言", "奇幻言情", "衍生言情", "二次元言情"):
            self.assertEqual(deterministic("原创-" + category + "-近代现代", "", "jjwxc")["relation_type"], "romance", category)
        for category in ("现代都市纯爱", "现代幻想纯爱", "古代纯爱", "衍生纯爱", "未来幻想纯爱"):
            self.assertEqual(deterministic("原创-" + category, "", "jjwxc")["relation_type"], "danmei", category)
        self.assertEqual(deterministic("原创-百合", "", "jjwxc")["relation_type"], "baihe")
        self.assertEqual(deterministic("原创-衍生无CP", "", "jjwxc")["relation_type"], "no_cp")
        self.assertEqual(deterministic("原创-言-近代现代-爱情", "", "jjwxc")["relation_type"], "unknown")
        self.assertEqual(deterministic("原创-语言文学-现代", "", "jjwxc")["relation_type"], "unknown")
        self.assertEqual(deterministic("幻想现言", "", "jjwxc")["relation_type"], "unknown")
        self.assertEqual(deterministic("现代言情", "", "qimao")["relation_type"], "unknown")
        self.assertEqual(deterministic("现代言情", ["纯爱"], "qimao")["relation_type"], "danmei")
        self.assertEqual(deterministic("无CP", ["年代", "女主"], "fanqie")["relation_type"], "unknown")
        self.assertEqual(deterministic("现代", ["女主", "男主"], "jjwxc")["relation_type"], "unknown")

    def test_jinjiang_conflicting_evidence_does_not_use_description_or_ai(self):
        with tempfile.TemporaryDirectory() as td:
            calls = []
            def ai(**kwargs):
                calls.append(kwargs)
                return {"relation_type": "unknown", "confidence": .9, "status": "uncertain",
                        "evidence": ["category conflicts with tags"], "reasoning": "冲突无法消解"}
            result = classify(work_id="3", platform="jjwxc", category="现代言情", tags="无CP",
                              description="简介文本", ai=ai, db_path=Path(td)/"db.sqlite3")
            self.assertEqual(result["relation_type"], "unknown")
            self.assertEqual(len(calls), 0)
            self.assertFalse((Path(td)/"db.sqlite3").exists())

    def test_determined_category_does_not_call_ai_for_description_conflict(self):
        with tempfile.TemporaryDirectory() as td:
            calls = []
            def ai(**kwargs):
                calls.append(kwargs)
                return {"relation_type": "unknown", "confidence": .9, "status": "uncertain",
                        "evidence": ["conflict"], "reasoning": "conflicting explicit sources"}
            result = classify(work_id="5", platform="jjwxc", category="现代言情", tags="",
                               description="本书主打纯爱关系", ai=ai, db_path=Path(td)/"db.sqlite3")
            self.assertEqual(result["relation_type"], "romance")
            self.assertEqual(len(calls), 0)

    def test_unknown_display_group_preserves_true_unknown(self):
        summary = summarize_relation_types(["unknown", "no_cp", "unknown"], unknown_as_no_cp_display=True)
        self.assertEqual(summary["true_relation_counts"]["unknown"], 2)
        self.assertEqual(summary["display_counts"]["no_cp"], 3)
        self.assertEqual(summary["display_counts"]["unknown"], 0)

    def test_ai_cache_hash_and_prompt_version(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "test.sqlite3"
            calls = []
            def ai(**kwargs):
                calls.append(kwargs)
                return {"relation_type": "romance", "confidence": .91, "status": "confirmed",
                        "evidence": ["她与他相爱"], "reasoning": "明确爱情关系"}
            args = dict(work_id="1", platform="fanqie", description="她与他相爱", ai=ai, db_path=path)
            a = classify(**args)
            b = classify(**args)
            self.assertEqual(a["relation_type"], "romance")
            self.assertTrue(b["cached"])
            self.assertEqual(len(calls), 1)
            classify(**{**args, "description": "他們成为伙伴"})
            self.assertEqual(len(calls), 2)

    def test_absent_description_stays_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            out = classify(work_id="2", platform="qimao", db_path=Path(td)/"db.sqlite3")
            self.assertEqual(out["relation_type"], "unknown")
            self.assertEqual(out["status"], "uncertain")

    def test_jinjiang_description_only_cannot_call_ai_or_create_cache(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)/"db.sqlite3"
            first = classify(work_id="4", platform="jjwxc", description="同一简介", db_path=path)
            calls = []
            def ai(**kwargs):
                calls.append(kwargs)
                return {"relation_type": "danmei", "confidence": .9, "status": "confirmed"}
            second = classify(work_id="4", platform="jjwxc", description="同一简介", ai=ai, db_path=path)
            self.assertFalse(first["cached"])
            self.assertEqual(second["relation_type"], "unknown")
            self.assertEqual(len(calls), 0)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
