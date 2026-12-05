from __future__ import annotations

import hashlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
import pytest

from analysis.standard_feature_database import migration_sql
from scripts.validation.verify_task6_migration_isolated import run_api_checks


ROOT = Path(__file__).resolve().parents[1]
PRE_STANDARD_BACKUP = Path(os.environ.get("NOVELSCOPE_TEST_PRE_STANDARD_SNAPSHOT", ""))
RETAINED_STANDARD_BACKUP = Path(os.environ.get("NOVELSCOPE_TEST_RETAINED_STANDARD_SNAPSHOT", ""))
LEGACY_TABLES = ("works", "feature_entities", "feature_work_relations", "feature_original_tags", "feature_review_logs")


def _copy_read_only(source_path: Path, target_path: Path) -> None:
    source = sqlite3.connect(f"file:{source_path.resolve().as_posix()}?mode=ro", uri=True)
    target = sqlite3.connect(target_path)
    try:
        source.backup(target)
        target.commit()
    finally:
        target.close()
        source.close()


def _legacy_table_hashes(db: sqlite3.Connection) -> dict[str, str]:
    result = {}
    for table in LEGACY_TABLES:
        rows = [tuple(row) for row in db.execute(f'SELECT * FROM "{table}" ORDER BY rowid')]
        content = repr(rows).encode("utf-8")
        result[table] = hashlib.sha256(content).hexdigest().upper()
    return result


class Task6MigrationRehearsalTests(unittest.TestCase):
    @pytest.mark.local_snapshot
    def test_retained_pre_and_post_standard_feature_snapshots_and_current_migration_path(self):
        """Rehearse against caller-supplied external test snapshots only."""
        if not os.environ.get("NOVELSCOPE_TEST_PRE_STANDARD_SNAPSHOT") or not os.environ.get("NOVELSCOPE_TEST_RETAINED_STANDARD_SNAPSHOT"):
            self.skipTest("set both external migration test snapshot paths to run this historical rehearsal")
        for source_path in (PRE_STANDARD_BACKUP.resolve(), RETAINED_STANDARD_BACKUP.resolve()):
            try:
                source_path.relative_to(ROOT)
            except ValueError:
                pass
            else:
                self.fail("migration test snapshots must be outside the project tree")
        self.assertTrue(PRE_STANDARD_BACKUP.is_file())
        self.assertTrue(RETAINED_STANDARD_BACKUP.is_file())

        with tempfile.TemporaryDirectory(prefix="novelscope-task6-retained-") as temp:
            temp_root = Path(temp)
            before_copy = temp_root / "pre_standard.sqlite3"
            after_copy = temp_root / "retained_standard.sqlite3"
            _copy_read_only(PRE_STANDARD_BACKUP, before_copy)
            _copy_read_only(RETAINED_STANDARD_BACKUP, after_copy)

            before = sqlite3.connect(before_copy)
            before.execute("PRAGMA foreign_keys=ON")
            before_hashes = _legacy_table_hashes(before)
            self.assertEqual(before.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertFalse(before.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='standard_feature_relations'").fetchone())
            # Rehearse only the schema generator currently shipped in code.
            # This is not represented as recovery of the missing historical SQL file.
            before.executescript(migration_sql())
            self.assertEqual(before.execute("SELECT COUNT(*) FROM standard_feature_concepts").fetchone()[0], 0)
            self.assertEqual(before.execute("SELECT COUNT(*) FROM standard_feature_relations").fetchone()[0], 0)
            self.assertEqual(before_hashes, _legacy_table_hashes(before))
            self.assertEqual(before.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(len(list(before.execute("PRAGMA foreign_key_check"))), 0)
            before.close()

            retained = sqlite3.connect(f"file:{after_copy.as_posix()}?mode=ro", uri=True)
            retained.execute("PRAGMA foreign_keys=ON")
            self.assertEqual(retained.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(len(list(retained.execute("PRAGMA foreign_key_check"))), 0)
            self.assertEqual(retained.execute("SELECT COUNT(*) FROM standard_feature_concepts").fetchone()[0], 522)
            self.assertEqual(retained.execute("SELECT COUNT(*) FROM standard_feature_relations").fetchone()[0], 425)
            self.assertEqual(retained.execute("SELECT COUNT(*) FROM standard_feature_evidence").fetchone()[0], 425)
            self.assertEqual(retained.execute("SELECT COUNT(DISTINCT work_pk) FROM standard_feature_batch_works WHERE batch_id='task7-sample200-v1'").fetchone()[0], 200)
            self.assertEqual(before_hashes, _legacy_table_hashes(retained))
            retained.close()

            # API checks run against the retained copy, never the formal DB.
            api = run_api_checks(after_copy)
            self.assertEqual(api["overview"]["sample_work_count"], 200)
            self.assertEqual(api["overview"]["feature_relation_count"], 425)
            self.assertEqual(api["overview"]["standard_concept_count"], 522)
            self.assertEqual(api["formal_relation_count"], 0)



if __name__ == "__main__":
    unittest.main()
