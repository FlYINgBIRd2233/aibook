from __future__ import annotations

import copy
import json
import unittest
from datetime import datetime
from unittest.mock import patch

from ingestion import detail_service
from ingestion import service


class FakeDetailStore:
    def __init__(self, works=2, *, completed_first=False):
        self.platform_id = 7
        self.works = {}
        self.snapshots = {}
        self.latest_by_work = {}
        self.tags = {}
        self.tasks = {}
        self.records = {}
        self.metric_observations = []
        self.rank_snapshots = []
        self.rank_items = []
        self.next_id = 100
        self.sql = []
        self.fail_after_snapshot = None
        self.tag_copy_limit = None
        for index in range(works):
            source_id = f"70000000000000000{index + 1}"
            platform_work_id = index + 1
            snapshot_id = index + 1
            word_count = 111 if completed_first and index == 0 else None
            self.works[source_id] = platform_work_id
            self.snapshots[snapshot_id] = {
                "work_snapshot_id": snapshot_id,
                "platform_work_id": platform_work_id,
                "captured_at_utc": datetime(2026, 10, 1),
                "title": f"Work {index + 1}", "author": "Author", "description": "Desc",
                "word_count": word_count,
                "word_count_raw": str(word_count) if word_count else None,
                "serial_status": "ongoing", "serial_status_raw": "连载",
                "latest_chapter": "chapter", "platform_updated_at_utc": None,
                "platform_updated_at_raw": None, "source_timezone": "Asia/Shanghai",
                "raw_attributes": None,
            }
            self.latest_by_work[platform_work_id] = self.snapshots[snapshot_id]
            self.tags[snapshot_id] = [
                {"tag_id": index * 10 + n, "raw_label": f"tag-{index}-{n}",
                 "source_order": n, "mapping_status": "approved"}
                for n in range(1, 7)
            ]


class FakeConnection:
    def __init__(self, store):
        self.store = store
        self.before = None
        self.committed = False
        self.rolled_back = False
        self.db_cursor = FakeCursor(self)

    def begin(self):
        self.before = copy.deepcopy({
            "tasks": self.store.tasks, "records": self.store.records,
            "snapshots": self.store.snapshots, "latest_by_work": self.store.latest_by_work,
            "tags": self.store.tags,
        })

    def cursor(self):
        return self.db_cursor

    def commit(self):
        self.committed = True
        self.before = None

    def rollback(self):
        self.rolled_back = True
        if self.before is not None:
            for key, value in self.before.items():
                setattr(self.store, key, value)
            self.before = None

    def close(self):
        pass


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.store = connection.store
        self.result = None
        self.results = []
        self.lastrowid = 0
        self.rowcount = 0
        self.snapshot_inserts = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql, params=None):
        normalized = " ".join(sql.lower().split())
        params = params or ()
        self.store.sql.append(normalized)
        self.result = None
        self.results = []
        self.rowcount = 0
        if normalized.startswith("select platform_id from platform"):
            self.result = {"platform_id": self.store.platform_id}
        elif normalized.startswith("select crawl_task_id,task_status,quality_status,task_config from crawl_task"):
            task = self.store.tasks.get(params[1])
            self.result = ({"crawl_task_id": task["crawl_task_id"], "task_status": task["task_status"],
                            "quality_status": task["quality_status"], "task_config": task["params"][-1]} if task else None)
        elif normalized.startswith("select platform_work_id from platform_work"):
            pwid = self.store.works.get(params[1])
            self.result = {"platform_work_id": pwid} if pwid else None
        elif normalized.startswith("select * from work_snapshot"):
            self.result = copy.deepcopy(self.store.latest_by_work.get(params[0]))
        elif normalized.startswith("select tag_id,raw_label,source_order,mapping_status from work_tag"):
            self.results = copy.deepcopy(self.store.tags.get(params[0], []))
        elif normalized.startswith("insert into crawl_task"):
            self.store.next_id += 1
            self.lastrowid = self.store.next_id
            self.store.tasks[params[1]] = {
                "crawl_task_id": self.lastrowid, "task_status": "complete",
                "quality_status": "complete", "params": params,
            }
            self.rowcount = 1
        elif normalized.startswith("insert into crawl_record"):
            self.store.next_id += 1
            self.lastrowid = self.store.next_id
            self.store.records[self.lastrowid] = params
            self.rowcount = 1
        elif normalized.startswith("insert into work_snapshot"):
            if self.store.fail_after_snapshot is not None and self.snapshot_inserts >= self.store.fail_after_snapshot:
                raise RuntimeError("injected snapshot failure")
            self.snapshot_inserts += 1
            self.store.next_id += 1
            self.lastrowid = self.store.next_id
            new_snapshot = {
                "work_snapshot_id": self.lastrowid, "platform_work_id": params[0],
                "captured_at_utc": params[2], "title": params[3], "author": params[4],
                "description": params[5], "word_count": params[6], "word_count_raw": params[7],
                "serial_status": params[8], "serial_status_raw": params[9],
                "latest_chapter": params[10], "platform_updated_at_utc": params[11],
                "platform_updated_at_raw": params[12], "source_timezone": params[13],
                "raw_attributes": json.loads(params[14]),
            }
            self.store.snapshots[self.lastrowid] = new_snapshot
            self.store.latest_by_work[params[0]] = new_snapshot
            self.rowcount = 1
        elif normalized.startswith("insert into work_tag"):
            target_id, source_id = params
            source = self.store.tags.get(source_id, [])
            count = len(source)
            if self.store.tag_copy_limit is not None:
                count = min(count, self.store.tag_copy_limit)
            self.store.tags[target_id] = copy.deepcopy(source[:count])
            self.rowcount = count
        elif normalized.startswith("update crawl_task set quality_status"):
            self.store.tasks[params[1]]["quality_status"] = params[0]
            self.rowcount = 1
        else:
            raise AssertionError(f"Unexpected SQL in atomic detail writer: {normalized}")

    def fetchone(self):
        return self.result

    def fetchall(self):
        return self.results


class AtomicFanqieDetailTests(unittest.TestCase):
    def setUp(self):
        self.store = FakeDetailStore()
        self.connection = FakeConnection(self.store)
        self.connect_patch = patch.object(detail_service, "connect", return_value=self.connection)
        self.connect_patch.start()
        self.addCleanup(self.connect_patch.stop)

    def results(self, count=2):
        now = datetime(2026, 11, 2, 1, 2, 3)
        return [{
            "source_work_id": f"70000000000000000{i + 1}", "source_url": f"https://fanqienovel.com/page/{i + 1}",
            "request_status": "success", "http_status": 200,
            "word_count_raw": str(12345 + i), "word_count_value": 12345 + i,
            "title": f"Work {i + 1}", "error": None, "fetched_at_utc": now,
        } for i in range(count)]

    def test_normal_batch_writes_task_records_snapshots_and_all_tags(self):
        original_snapshots = copy.deepcopy(self.store.snapshots)
        result = detail_service.import_fanqie_detail_batch_atomic(self.results(), batch_key="test-batch")
        self.assertEqual(result["updated_rows"], 2)
        self.assertTrue(self.connection.committed)
        self.assertFalse(self.connection.rolled_back)
        self.assertEqual(len(self.store.tasks), 1)
        self.assertEqual(len(self.store.records), 2)
        self.assertEqual(len(self.store.snapshots), 4)
        added = [sid for sid in self.store.tags if sid > 2]
        self.assertEqual(len(added), 2)
        self.assertEqual([len(self.store.tags[sid]) for sid in added], [6, 6])
        for original_id, latest_id in ((1, added[0]), (2, added[1])):
            self.assertEqual(self.store.tags[original_id], self.store.tags[latest_id])
        for snapshot_id, original in original_snapshots.items():
            self.assertEqual(self.store.snapshots[snapshot_id], original)
        self.assertEqual(self.store.metric_observations, [])
        self.assertEqual(self.store.rank_snapshots, [])
        self.assertEqual(self.store.rank_items, [])
        self.assertFalse(any("metric_observation" in sql for sql in self.store.sql))

    def test_same_batch_key_is_idempotent_after_commit(self):
        first = detail_service.import_fanqie_detail_batch_atomic(self.results(), batch_key="same-batch")
        counts = (len(self.store.tasks), len(self.store.records), len(self.store.snapshots), len(self.store.tags))
        second = detail_service.import_fanqie_detail_batch_atomic(self.results(), batch_key="same-batch")
        self.assertEqual(second["crawl_task_id"], first["crawl_task_id"])
        self.assertTrue(second["already_imported"])
        self.assertEqual(counts, (len(self.store.tasks), len(self.store.records), len(self.store.snapshots), len(self.store.tags)))

    def test_same_key_with_different_results_is_rejected(self):
        detail_service.import_fanqie_detail_batch_atomic(self.results(), batch_key="same-key")
        changed = self.results()
        changed[0]["word_count_raw"] = "54321"
        changed[0]["word_count_value"] = 54321
        with self.assertRaisesRegex(detail_service.FanqieDetailBatchError, "different result fingerprint"):
            detail_service.import_fanqie_detail_batch_atomic(changed, batch_key="same-key")

    def test_already_populated_word_count_is_skipped(self):
        self.store = FakeDetailStore(completed_first=True)
        self.connection = FakeConnection(self.store)
        with patch.object(detail_service, "connect", return_value=self.connection):
            result = detail_service.import_fanqie_detail_batch_atomic(self.results(), batch_key="skip-one")
        self.assertEqual(result["skipped_source_work_ids"], ["700000000000000001"])
        self.assertEqual(result["updated_rows"], 1)
        self.assertEqual(len(self.store.records), 1)
        self.assertEqual(len(self.store.tasks), 1)

    def test_missing_work_identity_rolls_back_without_task(self):
        missing = self.results(2)
        missing[1]["source_work_id"] = "7999999999999999999"
        with self.assertRaisesRegex(detail_service.FanqieDetailBatchError, "does not exist"):
            detail_service.import_fanqie_detail_batch_atomic(missing, batch_key="missing")
        self.assertEqual(self.store.tasks, {})
        self.assertEqual(self.store.records, {})
        self.assertTrue(self.connection.rolled_back)

    def test_tag_copy_count_mismatch_rolls_back_all_tables(self):
        self.store.tag_copy_limit = 5
        with self.assertRaisesRegex(detail_service.FanqieDetailBatchError, "tag count mismatch"):
            detail_service.import_fanqie_detail_batch_atomic(self.results(), batch_key="bad-tags")
        self.assertEqual(self.store.tasks, {})
        self.assertEqual(self.store.records, {})
        self.assertEqual(len(self.store.snapshots), 2)
        self.assertEqual(len(self.store.tags), 2)

    def test_mid_batch_exception_rolls_back_task_records_snapshots_and_tags(self):
        self.store.fail_after_snapshot = 1
        with self.assertRaisesRegex(RuntimeError, "injected"):
            detail_service.import_fanqie_detail_batch_atomic(self.results(), batch_key="injected-failure")
        self.assertEqual(self.store.tasks, {})
        self.assertEqual(self.store.records, {})
        self.assertEqual(len(self.store.snapshots), 2)
        self.assertEqual(len(self.store.tags), 2)
        self.assertTrue(self.connection.rolled_back)
        self.assertFalse(self.connection.committed)

    def test_indicator_writer_is_not_called(self):
        with patch.object(service, "_insert_metric", side_effect=AssertionError("must not be called")) as metric:
            detail_service.import_fanqie_detail_batch_atomic(self.results(), batch_key="no-metrics")
        metric.assert_not_called()

    def test_dry_run_rolls_back_all_batch_rows(self):
        result = detail_service.import_fanqie_detail_batch_atomic(self.results(), batch_key="dry", dry_run=True)
        self.assertEqual(result["database_writes"], 0)
        self.assertEqual(self.store.tasks, {})
        self.assertEqual(self.store.records, {})
        self.assertEqual(len(self.store.snapshots), 2)


if __name__ == "__main__":
    unittest.main()
