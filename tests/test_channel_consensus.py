from __future__ import annotations

import unittest
import csv
import io
import json
import sqlite3
import tempfile
from pathlib import Path
from unittest.mock import patch

from webapp import classification_data as cd


class ChannelConsensusTests(unittest.TestCase):
    def resolve(self, votes, *, platform="jjwxc", scope="total", existing=None, manual=None):
        rows = [
            {"rank_appearance_id": index + 1, "board_name": f"board-{index + 1}",
             "channel": channel, "rank_scope": scope, "batch_id": index + 1}
            for index, channel in enumerate(votes)
        ]
        return cd.resolve_work_channel(platform, "same-id", rows, existing, manual)

    def test_explicit_platform_channel_cases(self):
        cases = [
            ("jjwxc", "female", "female"),
            ("jjwxc", "male", "male"),
            ("qidian", "male", "male"),
            ("fanqie", "female", "female"),
            ("qimao", "female", "female"),
        ]
        for platform, selected, expected in cases:
            with self.subTest(platform=platform, selected=selected):
                result = self.resolve([selected], platform=platform)
                self.assertEqual(result["resolved_channel"], expected)
                self.assertEqual(result["channel_source"], "rank_metadata_consensus")

    def test_multiple_female_records_are_consensus(self):
        result = self.resolve(["female", "female", "female"])
        self.assertEqual((result["resolved_channel"], result["channel_status"]), ("female", "inferred"))
        self.assertEqual(result["channel_evidence"]["rank_record_count"], 3)

    def test_multiple_male_records_are_consensus(self):
        self.assertEqual(self.resolve(["male", "male"])["resolved_channel"], "male")

    def test_opposed_rank_channels_are_conflict(self):
        result = self.resolve(["female", "male"])
        self.assertEqual((result["resolved_channel"], result["channel_status"]), ("unknown", "conflict"))
        self.assertEqual(len(result["conflict_details"]), 2)

    def test_only_all_is_unknown(self):
        result = self.resolve(["all"])
        self.assertEqual((result["resolved_channel"], result["channel_status"]), ("unknown", "pending"))

    def test_only_unknown_and_blank_are_unknown(self):
        self.assertEqual(self.resolve(["unknown", ""])["resolved_channel"], "unknown")

    def test_manual_confirmation_takes_priority(self):
        result = self.resolve(["female"], manual={"channel": "male", "evidence": "reviewed"})
        self.assertEqual((result["resolved_channel"], result["channel_status"], result["channel_source"]),
                         ("male", "conflict", "manual"))

    def test_manual_value_is_preserved_when_new_rank_opposes_it(self):
        result = self.resolve(["female"], manual={"channel": "male"})
        self.assertEqual(result["resolved_channel"], "male")
        self.assertEqual(result["channel_status"], "conflict")

    def test_same_work_on_multiple_boards_uses_consensus(self):
        self.assertEqual(self.resolve(["female", "female"])["resolved_channel"], "female")

    def test_same_platform_work_identities_are_independent(self):
        # Resolver identity includes platform in its evidence; each work receives only its own rank rows.
        female = cd.resolve_work_channel("jjwxc", "same-id", [{"channel": "female"}])
        male = cd.resolve_work_channel("qidian", "same-id", [{"channel": "male"}])
        self.assertEqual((female["resolved_channel"], male["resolved_channel"]), ("female", "male"))
        self.assertNotEqual(female["channel_evidence"]["platform"], male["channel_evidence"]["platform"])

    def test_total_scope_can_still_be_female(self):
        self.assertEqual(self.resolve(["female"], scope="total")["resolved_channel"], "female")

    def test_category_scope_can_still_be_male(self):
        self.assertEqual(self.resolve(["male"], scope="category")["resolved_channel"], "male")

    def test_all_and_unknown_do_not_vote_against_explicit_gender(self):
        self.assertEqual(self.resolve(["all", "unknown", "female"])["resolved_channel"], "female")

    def test_scope_and_board_name_do_not_create_a_vote(self):
        result = cd.resolve_work_channel("jjwxc", "id", [
            {"channel": "all", "rank_scope": "total", "board_name": "女频月榜"}
        ])
        self.assertEqual(result["resolved_channel"], "unknown")

    def test_empty_rank_history_uses_existing_dictionary_result(self):
        result = self.resolve([], existing="female")
        self.assertEqual((result["resolved_channel"], result["channel_source"]), ("female", "dictionary_rule"))

    def test_manual_confirmation_without_conflict_is_confirmed(self):
        result = self.resolve(["male"], manual={"channel": "male"})
        self.assertEqual((result["resolved_channel"], result["channel_status"]), ("male", "confirmed"))

    def test_import_updates_work_channel_and_flags_multi_board_conflict(self):
        with tempfile.TemporaryDirectory(prefix="channel-import-") as temp:
            path = Path(temp) / "isolated.sqlite3"
            with patch.object(cd, "DB_PATH", path):
                male = self._csv("qimao", "same-work", "male", "1")
                female = self._csv("qimao", "same-work", "female", "2")
                cd.import_confirmed("male.csv", male, "qimao", self._metadata("male"))
                cd.import_confirmed("female.csv", female, "qimao", self._metadata("female"))
                db = sqlite3.connect(path)
                try:
                    work_gender = db.execute("SELECT gender FROM works WHERE platform='qimao' AND platform_work_id='same-work'").fetchone()[0]
                    rank_channels = [row[0] for row in db.execute("SELECT channel FROM rank_appearances ORDER BY rank_appearance_id")]
                    classification = json.loads(db.execute("SELECT classification_json FROM appearances ORDER BY appearance_id DESC LIMIT 1").fetchone()[0])
                    relation_count = db.execute("SELECT COUNT(*) FROM female_relation_classifications WHERE platform='qimao' AND platform_work_id='same-work'").fetchone()[0]
                finally:
                    db.close()
                self.assertIsNone(work_gender)
                self.assertEqual(rank_channels, ["male", "female"])
                self.assertEqual((classification["channel"], classification["channel_status"]), ("unknown", "conflict"))
                self.assertEqual(classification["classification_status"], "\u9891\u9053\u51b2\u7a81\u5f85\u590d\u6838")
                self.assertEqual(relation_count, 0)

    def test_confirmed_channels_sync_for_all_four_platforms(self):
        cases = [
            ("jjwxc", "female", "晋江月榜", "月榜", "2026-11"),
            ("qidian", "male", "起点综合榜", "日榜", "2026-11-08"),
            ("fanqie", "female", "番茄新书日榜", "日榜", "2026-11-08"),
            ("qimao", "female", "七猫女频大热榜", "月榜", "2026-11"),
        ]
        with tempfile.TemporaryDirectory(prefix="channel-platform-import-") as temp:
            path = Path(temp) / "isolated.sqlite3"
            with patch.object(cd, "DB_PATH", path):
                for index, (platform, channel, board, period_type, period_code) in enumerate(cases):
                    filename = f"platform-{index}.csv"
                    payload = self._csv(platform, "shared-id", channel, "1", board)
                    cd.import_confirmed(filename, payload, platform,
                                        self._metadata(channel, platform, board, period_type, period_code))
                db = sqlite3.connect(path)
                try:
                    works = db.execute("SELECT platform,platform_work_id,gender FROM works ORDER BY platform").fetchall()
                    ranks = db.execute("SELECT work_pk,channel,rank_scope FROM rank_appearances ORDER BY rank_appearance_id").fetchall()
                    classes = [json.loads(row[0]) for row in db.execute("SELECT classification_json FROM appearances ORDER BY appearance_id")]
                finally:
                    db.close()
                self.assertEqual([(row[0], row[2]) for row in works],
                                 [("fanqie", "女频"), ("jjwxc", "女频"), ("qidian", "男频"), ("qimao", "女频")])
                self.assertEqual([row[1] for row in works], ["shared-id"] * 4)
                self.assertEqual([row[1] for row in ranks], ["female", "male", "female", "female"])
                self.assertTrue(all(row[2] == "total" for row in ranks))
                self.assertEqual([row["channel"] for row in classes], ["female", "male", "female", "female"])

    def test_manual_channel_survives_reimport_and_opposing_rank_is_flagged(self):
        with tempfile.TemporaryDirectory(prefix="channel-manual-") as temp:
            path = Path(temp) / "isolated.sqlite3"
            with patch.object(cd, "DB_PATH", path):
                first = self._csv("qimao", "same-work", "female", "1")
                second = self._csv("qimao", "same-work", "female", "2").replace(b"title-same-work", b"updated-title")
                cd.import_confirmed("first.csv", first, "qimao", self._metadata("female"))
                db = sqlite3.connect(path)
                try:
                    work_pk = db.execute("SELECT work_pk FROM works WHERE platform='qimao' AND platform_work_id='same-work'").fetchone()[0]
                finally:
                    db.close()
                cd.confirm_work_channel(work_pk, "male", "manual review")
                cd.import_confirmed("second.csv", second, "qimao", self._metadata("female"))
                db = sqlite3.connect(path)
                try:
                    work_gender = db.execute("SELECT gender FROM works WHERE work_pk=?", (work_pk,)).fetchone()[0]
                    channels = [row[0] for row in db.execute("SELECT channel FROM rank_appearances WHERE work_pk=? ORDER BY rank_appearance_id", (work_pk,))]
                    classification = json.loads(db.execute("SELECT classification_json FROM appearances ORDER BY appearance_id DESC LIMIT 1").fetchone()[0])
                finally:
                    db.close()
                self.assertEqual(work_gender, "男频")
                self.assertEqual(channels, ["female", "female"])
                self.assertEqual(classification["channel"], "male")
                self.assertEqual(classification["channel_status"], "conflict")
                self.assertEqual(classification["classification_source"], "manual_user")

    @staticmethod
    def _csv(platform, work_id, channel, rank_position, board="七猫女频大热榜"):
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(["platform_code", "channel", "rank_scope", "rank_name", "rank_type", "rank_period",
                         "collected_at", "rank_position", "platform_work_id", "title", "author",
                         "original_category", "tags", "description"])
        writer.writerow([platform, channel, "total", board, "大热榜", "2026-11",
                         "2026-11-08 22:37:00", rank_position, work_id, f"title-{work_id}", "author",
                         "都市 / 都市高武", "[]", "description"])
        return stream.getvalue().encode("utf-8-sig")

    @staticmethod
    def _metadata(channel, platform="qimao", rank_name="七猫女频大热榜", period_type="月榜", period_code="2026-11"):
        return {"platform": platform, "rank_name": rank_name, "rank_category": "non_new_book",
                "rank_scope": "total", "channel": channel, "platform_category": "不适用",
                "period_type": period_type, "period_code": period_code, "period_code_confirmed": True}


if __name__ == "__main__":
    unittest.main()
