from __future__ import annotations

import csv
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from webapp import classification_data as cd
from webapp.app import app


DAY = "\u65e5\u699c"
NEWBIE = "\u664b\u6c5f\u65b0\u624b\u91d1\u699c"


def synthetic_newbie_csv() -> tuple[str, bytes, list[dict[str, str]]]:
    categories = [f"synthetic-category-{i:02d}" for i in range(18)]
    fields = ["platform_code", "collected_at", "platform_work_id", "work_url", "title", "author",
              "channel", "original_category", "tags", "description", "rank_name", "rank_type", "rank_position"]
    rows = []
    for category_index, category in enumerate(categories):
        for rank in range(1, 21):
            rows.append({"platform_code": "jinjiang", "collected_at": "2026-11-09 12:00",
                         "platform_work_id": str(900000 + category_index * 20 + rank),
                         "work_url": f"https://example.test/{category_index}-{rank}",
                         "title": f"Synthetic title {category_index}-{rank}", "author": "Synthetic Author",
                         "channel": "女频", "original_category": category, "tags": "[]",
                         "description": "Synthetic description", "rank_name": NEWBIE,
                         "rank_type": "新书榜", "rank_position": str(rank)})
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    return "synthetic-jjwxc-newbie.csv", ("\ufeff" + output.getvalue()).encode("utf-8"), rows


class JinjiangMultiCategoryImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="novelscope-jj-multi-")
        self.db_path = Path(self.temp.name) / "isolated.sqlite3"
        self.patch = patch.object(cd, "DB_PATH", self.db_path)
        self.patch.start()

    def tearDown(self) -> None:
        self.patch.stop()
        self.temp.cleanup()

    def test_http_preview_route_returns_category_distribution_used_by_page(self) -> None:
        filename, content, _ = synthetic_newbie_csv()
        response = TestClient(app).post(
            "/api/v1/classification/preview",
            files={"file": (filename, content, "text/csv")},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["row_count"], 360)
        self.assertEqual(payload["metadata_suggestion"]["category_mode"], "multiple")
        self.assertEqual(payload["mappings"][0]["mapping"]["category"], "original_category")
        self.assertEqual(len(payload["category_distribution"]), 18)
        self.assertEqual(payload["category_missing_count"], 0)
        self.assertEqual(payload["same_category_duplicate_rank_count"], 0)
        self.assertEqual(payload["cross_category_shared_rank_count"], 20)

    def test_synthetic_newbie_csv_preview_and_import_keeps_independent_category_ranks(self) -> None:
        filename, content, source_rows = synthetic_newbie_csv()
        preview = cd.preview_file(filename, content, "jjwxc")
        suggestion = preview["metadata_suggestion"]
        self.assertEqual(preview["encoding"], "UTF-8 BOM")
        self.assertEqual(suggestion["rank_name"], NEWBIE)
        self.assertEqual(suggestion["rank_category"], "new_book")
        self.assertEqual(suggestion["rank_scope"], "category")
        self.assertEqual(suggestion["channel"], "female")
        self.assertEqual(suggestion["category_mode"], "multiple")
        self.assertEqual(len(preview["category_distribution"]), 18)
        self.assertEqual(preview["category_missing_count"], 0)
        self.assertEqual(preview["same_category_duplicate_rank_count"], 0)
        self.assertEqual(preview["cross_category_shared_rank_count"], 20)
        self.assertTrue(all(item["work_count"] == 20 and item["rank_min"] == 1 and item["rank_max"] == 20
                            for item in preview["category_distribution"]))

        metadata = {**suggestion, "platform": "jjwxc", "rank_category": "new_book",
                    "rank_scope": "category", "channel": "female", "category_mode": "multiple",
                    "period_type": DAY, "period_code": "2026-11-09", "period_code_confirmed": True}
        result = cd.import_confirmed(filename, content, "jjwxc", metadata)
        self.assertEqual(result["appearances"], len(source_rows))

        db = sqlite3.connect(self.db_path)
        groups = db.execute("""SELECT platform_category,COUNT(*),MIN(CAST(rank_position AS INTEGER)),
            MAX(CAST(rank_position AS INTEGER)) FROM rank_appearances GROUP BY platform_category""").fetchall()
        self.assertEqual(len(groups), 18)
        self.assertTrue(all(count == 20 and low == 1 and high == 20 for _, count, low, high in groups))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rank_appearances").fetchone()[0], len(source_rows))
        self.assertEqual(db.execute("""SELECT COUNT(*) FROM rank_appearances r JOIN works w USING(work_pk)
            WHERE r.platform_category<>w.original_category""").fetchone()[0], 0)
        saved = json.loads(db.execute("SELECT rank_metadata_json FROM import_batches").fetchone()[0])
        self.assertEqual(saved["category_mode"], "multiple")
        self.assertEqual(len(saved["category_values"]), 18)
        self.assertEqual((saved["rank_scope"], saved["channel"], saved["period_type"], saved["period_code"]),
                         ("category", "female", DAY, "2026-11-09"))
        db.close()

        queried = cd.rank_records({"platform": "jjwxc", "platform_category": source_rows[0]["original_category"]},
                                  page_size=100)
        self.assertEqual(queried["total"], 20)

    def test_missing_category_stays_empty_and_is_reported_without_inheriting_previous_row(self) -> None:
        filename, content, rows = synthetic_newbie_csv()
        rows[0]["original_category"] = ""
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
        content = ("\ufeff" + output.getvalue()).encode("utf-8")
        preview = cd.preview_file("jjwxc-newbie-missing-category.csv", content, "jjwxc")
        self.assertEqual(preview["category_missing_count"], 1)
        self.assertEqual(preview["preview"][0]["normalized"].get("category"), "")
        metadata = {**preview["metadata_suggestion"], "platform": "jjwxc", "rank_category": "new_book",
                    "rank_scope": "category", "channel": "female", "category_mode": "multiple",
                    "period_type": DAY, "period_code": "2026-11-09", "period_code_confirmed": True}
        cd.import_confirmed("jjwxc-newbie-missing-category.csv", content, "jjwxc", metadata)
        db = sqlite3.connect(self.db_path)
        missing = db.execute("SELECT platform_category FROM rank_appearances WHERE source_row=2").fetchone()[0]
        self.assertEqual(missing, "")
        normalized = json.loads(db.execute("SELECT normalized_json FROM appearances WHERE source_row=2").fetchone()[0])
        self.assertTrue(any("\u5f85\u68c0\u67e5" in issue for issue in normalized["quality_issues"]))
        warnings = json.loads(db.execute("SELECT warnings FROM imports").fetchone()[0])
        self.assertTrue(any("original category is missing" in warning for warning in warnings))
        db.close()

    def test_same_work_same_rank_in_two_categories_keeps_two_appearances(self) -> None:
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["platform_code", "collected_at", "platform_work_id", "work_url", "title", "author",
                         "channel", "original_category", "tags", "description", "rank_name", "rank_type", "rank_position"])
        writer.writerow(["jinjiang", "2026-11-09 12:00", "9001", "https://example.test/9001", "same", "author",
                         "女频", "古代言情", "[]", "", NEWBIE, "新书榜", "1"])
        writer.writerow(["jinjiang", "2026-11-09 12:00", "9001", "https://example.test/9001", "same", "author",
                         "女频", "现代言情", "[]", "", NEWBIE, "新书榜", "1"])
        content = ("\ufeff" + output.getvalue()).encode("utf-8")
        meta = {"platform": "jjwxc", "rank_name": NEWBIE, "rank_category": "new_book", "rank_scope": "category",
                "channel": "female", "category_mode": "multiple", "period_type": DAY,
                "period_code": "2026-11-09", "period_code_confirmed": True}
        cd.import_confirmed("same-work-two-categories.csv", content, "jjwxc", meta)
        db = sqlite3.connect(self.db_path)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM works").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rank_appearances").fetchone()[0], 2)
        self.assertEqual({r[0] for r in db.execute("SELECT platform_category FROM rank_appearances")},
                         {"古代言情", "现代言情"})
        db.close()


if __name__ == "__main__":
    unittest.main()
