from __future__ import annotations

import unittest
import os
from datetime import datetime, timezone
from uuid import uuid4
from unittest.mock import patch

import pytest
pytest.importorskip("pymysql")

from ingestion.database import connect

pytestmark = pytest.mark.mysql_integration

_MYSQL_TEST_DATABASE = os.environ.get("NOVELSCOPE_TEST_MYSQL_DATABASE", "")
_MYSQL_TEST_CONFIGURED = (
    _MYSQL_TEST_DATABASE.endswith(("_test", "_tests"))
    and all(os.environ.get(name) for name in (
        "NOVELSCOPE_TEST_MYSQL_HOST", "NOVELSCOPE_TEST_MYSQL_USER", "NOVELSCOPE_TEST_MYSQL_PASSWORD"
    ))
)


class CrossRankIdentityTransactionTests(unittest.TestCase):
    @unittest.skipUnless(_MYSQL_TEST_CONFIGURED, "requires an explicitly configured disposable MySQL test database")
    @patch("ingestion.database.load_env_file")
    @patch.dict(os.environ, {
        "DB_HOST": os.environ.get("NOVELSCOPE_TEST_MYSQL_HOST", ""),
        "DB_PORT": os.environ.get("NOVELSCOPE_TEST_MYSQL_PORT", "3306"),
        "DB_NAME": _MYSQL_TEST_DATABASE,
        "DB_USER": os.environ.get("NOVELSCOPE_TEST_MYSQL_USER", ""),
        "DB_PASSWORD": os.environ.get("NOVELSCOPE_TEST_MYSQL_PASSWORD", ""),
    })
    def test_one_platform_work_has_independent_rank_snapshots_and_is_idempotent(self):
        table_names = ("platform_work", "crawl_task", "crawl_record", "work_snapshot", "rank_snapshot", "rank_item")
        connection = connect()
        baseline = {}
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT platform_id FROM platform WHERE platform_code='fanqie'")
                platform_id = int(cursor.fetchone()["platform_id"])
                cursor.execute(
                    """SELECT definition_code,rank_definition_id FROM rank_definition
                       WHERE platform_id=%s AND definition_code IN (%s,%s)""",
                    (platform_id, "rank_1_2_1140", "rank_1_1_1141"),
                )
                definitions = {row["definition_code"]: int(row["rank_definition_id"]) for row in cursor.fetchall()}
                if len(definitions) != 2:
                    self.skipTest("two seeded Fanqie rank definitions are required")
                for table in table_names:
                    cursor.execute(f"SELECT COUNT(*) AS n FROM `{table}`")
                    baseline[table] = int(cursor.fetchone()["n"])

            now = datetime.now(timezone.utc).replace(tzinfo=None)
            token = uuid4().hex
            source_id = f"v13-test-{token}"
            key = f"v13-cross-rank:{token}"
            connection.begin()
            with connection.cursor() as cursor:
                cursor.execute(
                    """INSERT INTO platform_work
                       (platform_id,source_work_id,canonical_url,identity_method,identity_confidence,first_seen_at_utc,last_seen_at_utc)
                       VALUES (%s,%s,NULL,'source_id',1,%s,%s)
                       ON DUPLICATE KEY UPDATE platform_work_id=LAST_INSERT_ID(platform_work_id)""",
                    (platform_id, source_id, now, now),
                )
                platform_work_id = int(cursor.lastrowid)
                identity_ids = {platform_work_id}
                items = []
                for index, (definition_code, rank_position) in enumerate((("rank_1_2_1140", 3), ("rank_1_1_1141", 7))):
                    task_key = f"{key}:{index}"
                    cursor.execute(
                        """INSERT INTO platform_work
                           (platform_id,source_work_id,canonical_url,identity_method,identity_confidence,first_seen_at_utc,last_seen_at_utc)
                           VALUES (%s,%s,NULL,'source_id',1,%s,%s)
                           ON DUPLICATE KEY UPDATE platform_work_id=LAST_INSERT_ID(platform_work_id)""",
                        (platform_id, source_id, now, now),
                    )
                    self.assertEqual(int(cursor.lastrowid), platform_work_id)
                    cursor.execute(
                        """INSERT INTO crawl_task
                           (platform_id,task_type,idempotency_key,started_at_utc,task_status,quality_status,input_row_count)
                           VALUES (%s,'test',%s,%s,'complete','complete',1)
                           ON DUPLICATE KEY UPDATE crawl_task_id=LAST_INSERT_ID(crawl_task_id)""",
                        (platform_id, task_key, now),
                    )
                    task_id = int(cursor.lastrowid)
                    cursor.execute(
                        """INSERT INTO crawl_record
                           (crawl_task_id,platform_work_id,source_record_key,record_status,quality_status,recorded_at_utc,raw_record)
                           VALUES (%s,%s,'fixture','success','complete',%s,%s)
                           ON DUPLICATE KEY UPDATE crawl_record_id=LAST_INSERT_ID(crawl_record_id)""",
                        (task_id, platform_work_id, now, '{"fixture":true}'),
                    )
                    record_id = int(cursor.lastrowid)
                    cursor.execute(
                        """INSERT INTO work_snapshot
                           (platform_work_id,crawl_record_id,captured_at_utc,title,word_count,word_count_raw,raw_attributes)
                           VALUES (%s,%s,%s,%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE work_snapshot_id=LAST_INSERT_ID(work_snapshot_id)""",
                        (platform_work_id, record_id, now, f"Fixture {definition_code}", rank_position * 1000,
                         str(rank_position * 1000), '{"fixture":true}'),
                    )
                    snapshot_id = int(cursor.lastrowid)
                    cursor.execute(
                        """INSERT INTO rank_snapshot
                           (rank_definition_id,crawl_task_id,captured_at_utc,snapshot_status,source_batch_key,raw_metadata)
                           VALUES (%s,%s,%s,'complete',%s,%s)
                           ON DUPLICATE KEY UPDATE rank_snapshot_id=LAST_INSERT_ID(rank_snapshot_id)""",
                        (definitions[definition_code], task_id, now, task_key, '{"fixture":true}'),
                    )
                    rank_snapshot_id = int(cursor.lastrowid)
                    cursor.execute(
                        """INSERT INTO rank_snapshot
                           (rank_definition_id,crawl_task_id,captured_at_utc,snapshot_status,source_batch_key,raw_metadata)
                           VALUES (%s,%s,%s,'complete',%s,%s)
                           ON DUPLICATE KEY UPDATE rank_snapshot_id=LAST_INSERT_ID(rank_snapshot_id)""",
                        (definitions[definition_code], task_id, now, task_key, '{"fixture":true}'),
                    )
                    self.assertEqual(int(cursor.lastrowid), rank_snapshot_id)
                    cursor.execute(
                        """INSERT INTO rank_item
                           (rank_snapshot_id,platform_work_id,crawl_record_id,rank_position,raw_record)
                           VALUES (%s,%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE rank_item_id=LAST_INSERT_ID(rank_item_id)""",
                        (rank_snapshot_id, platform_work_id, record_id, rank_position, '{"fixture":true}'),
                    )
                    items.append((rank_snapshot_id, int(cursor.lastrowid), rank_position, snapshot_id))

                    # Repeating all natural-key inserts in the same batch must resolve to existing rows.
                    cursor.execute(
                        """INSERT INTO rank_item
                           (rank_snapshot_id,platform_work_id,crawl_record_id,rank_position,raw_record)
                           VALUES (%s,%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE rank_item_id=LAST_INSERT_ID(rank_item_id)""",
                        (rank_snapshot_id, platform_work_id, record_id, rank_position, '{"fixture":true}'),
                    )
                    self.assertEqual(int(cursor.lastrowid), items[-1][1])
                    identity_ids.add(platform_work_id)

                self.assertEqual(len(identity_ids), 1)
                self.assertEqual(len({item[0] for item in items}), 2)
                self.assertEqual([item[2] for item in items], [3, 7])
                self.assertEqual(len({item[3] for item in items}), 2)
                cursor.execute(
                    """SELECT rd.definition_code,rs.rank_snapshot_id,ri.rank_position,ws.word_count
                       FROM rank_item ri JOIN rank_snapshot rs USING(rank_snapshot_id)
                       JOIN rank_definition rd USING(rank_definition_id)
                       JOIN work_snapshot ws USING(crawl_record_id)
                       WHERE ri.platform_work_id=%s AND rs.source_batch_key LIKE %s
                       ORDER BY rd.definition_code""",
                    (platform_work_id, f"{key}:%"),
                )
                observed = cursor.fetchall()
                self.assertEqual(len(observed), 2)
                self.assertEqual({int(row["rank_position"]) for row in observed}, {3, 7})
                self.assertEqual({int(row["word_count"]) for row in observed}, {3000, 7000})
                cursor.execute("SELECT COUNT(*) AS n FROM platform_work WHERE platform_work_id=%s", (platform_work_id,))
                self.assertEqual(int(cursor.fetchone()["n"]), 1)
                cursor.execute("SELECT COUNT(*) AS n FROM rank_item WHERE rank_snapshot_id IN (%s,%s)",
                               (items[0][0], items[1][0]))
                self.assertEqual(int(cursor.fetchone()["n"]), 2)
        finally:
            connection.rollback()
            connection.close()

        verify = connect()
        try:
            with verify.cursor() as cursor:
                for table, previous in baseline.items():
                    cursor.execute(f"SELECT COUNT(*) AS n FROM `{table}`")
                    self.assertEqual(int(cursor.fetchone()["n"]), previous, f"{table} changed after rollback")
        finally:
            verify.close()


if __name__ == "__main__":
    unittest.main()
