from __future__ import annotations

import csv
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webapp import classification_data as cd


def synthetic_csv(platform: str, work_id: str, channel: str, category: str, tags: str) -> tuple[str, bytes]:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(("platform_code", "work_id", "title", "author", "gender", "original_category", "tags", "description"))
    writer.writerow((platform, work_id, f"合成作品-{work_id}", "合成作者", channel, category, tags, "仅用于自动化测试的合成简介"))
    board_hint = "_月榜" if platform == "jjwxc" else ""
    return f"synthetic_{platform}{board_hint}_{work_id}.csv", output.getvalue().encode("utf-8-sig")


def first_source_category(rules: dict, platform: str, label: str | None = None) -> tuple[str, str]:
    items = rules["male"].items()
    if label is not None:
        items = ((key, value) for key, value in items if key == label)
    for category, platforms in items:
        values = platforms.get(platform, [])
        if values:
            return category, values[0]
    raise AssertionError(f"No synthetic source category is configured for {platform} / {label}")


class SyntheticClassificationPipelineTests(unittest.TestCase):
    def test_six_platform_channel_scenarios_use_only_synthetic_rows(self):
        rules = cd.dictionary()
        qidian_expected, qidian_category = first_source_category(rules, "qidian", "历史")
        fanqie_expected, fanqie_category = first_source_category(rules, "fanqie")
        qimao_expected, qimao_category = first_source_category(rules, "qimao")
        files = [
            synthetic_csv("qidian", "synthetic-qidian-male", "male", qidian_category, "穿越"),
            synthetic_csv("fanqie", "synthetic-fanqie-male", "male", fanqie_category, "系统"),
            synthetic_csv("qimao", "synthetic-qimao-male", "male", qimao_category, "穿越"),
            synthetic_csv("qimao", "synthetic-qimao-female", "female", "现代言情", "现代言情"),
            synthetic_csv("fanqie", "synthetic-fanqie-female", "female", "现言脑洞", "纯爱"),
            synthetic_csv("jjwxc", "synthetic-jjwxc-female", "female", "原创-言情-近代现代-爱情", ""),
        ]

        with tempfile.TemporaryDirectory(prefix="novelscope-synthetic-classification-") as temp:
            data_dir = Path(temp) / "data"
            db_path = data_dir / "isolated.sqlite3"
            with patch.object(cd, "DB_PATH", db_path), patch.object(cd, "DATA_DIR", data_dir), patch.object(cd, "overview", return_value={}):
                summary = cd.import_files(files)
            self.assertEqual(len(summary["imports"]), 6)
            db = sqlite3.connect(db_path)
            db.row_factory = sqlite3.Row
            try:
                rows = [
                    (row["platform"], json.loads(row["normalized_json"]), json.loads(row["classification_json"]))
                    for row in db.execute("SELECT platform,normalized_json,classification_json FROM appearances")
                ]
                self.assertEqual(db.execute("SELECT COUNT(*) FROM female_relation_classifications").fetchone()[0], 3)
            finally:
                db.close()

        self.assertEqual(len(rows), 6)
        self.assertTrue(all(result["dictionary_version"] == "1.3.3" for _, _, result in rows))
        by_id = {normalized["work_id"]: (platform, result) for platform, normalized, result in rows}
        self.assertEqual(by_id["synthetic-qidian-male"][1]["unified_category_l1"], qidian_expected)
        self.assertEqual(by_id["synthetic-fanqie-male"][1]["unified_category_l1"], fanqie_expected)
        self.assertEqual(by_id["synthetic-qimao-male"][1]["unified_category_l1"], qimao_expected)
        self.assertEqual(by_id["synthetic-jjwxc-female"][1]["classification_candidates"]["parsed_original_category"]["field_count"], 4)
        female_relations = [result["female_relation"] for _, normalized, result in rows if normalized["gender"] == "female"]
        self.assertTrue(all(relation in {"romance", "danmei", "baihe", "no_cp"} for relation in female_relations))


if __name__ == "__main__":
    unittest.main()
