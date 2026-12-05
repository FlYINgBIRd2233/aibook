from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ingestion import cli


class IngestionAdapterConfigTests(unittest.TestCase):
    def test_explicit_directory_resolves_synthetic_adapter(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter_dir = Path(temp_dir)
            adapter = adapter_dir / "sample_adapter.py"
            adapter.write_text("VALUE = 'synthetic'\n", encoding="utf-8")

            self.assertEqual(cli.resolve_adapter_path("sample_adapter.py", adapter_dir), adapter.resolve())

    def test_environment_variable_configures_adapter_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter = Path(temp_dir) / "sample_adapter.py"
            adapter.write_text("VALUE = 'synthetic'\n", encoding="utf-8")
            with patch.dict(os.environ, {cli.ADAPTER_DIR_ENV: temp_dir}):
                self.assertEqual(cli.resolve_adapter_path("sample_adapter.py"), adapter.resolve())

    def test_unconfigured_adapter_has_actionable_error(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "--adapter-dir"):
                cli.resolve_adapter_path("sample_adapter.py")

    def test_unconfigured_fanqie_command_fails_before_database_lookup(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(cli, "_fanqie_target") as target:
            with self.assertRaisesRegex(RuntimeError, "--adapter-dir"):
                cli.export_fanqie_csv(Path("unused.csv"))
        target.assert_not_called()

    def test_missing_configured_directory_and_module_are_reported(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            missing_dir = Path(temp_dir) / "missing"
            with self.assertRaisesRegex(FileNotFoundError, "Configured external adapter directory"):
                cli.resolve_adapter_path("sample_adapter.py", missing_dir)
            with self.assertRaisesRegex(FileNotFoundError, "sample_adapter.py"):
                cli.resolve_adapter_path("sample_adapter.py", Path(temp_dir))

    def test_loader_imports_only_synthetic_adapter(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            adapter = Path(temp_dir) / "sample_adapter.py"
            adapter.write_text("VALUE = 'synthetic'\n", encoding="utf-8")
            module = cli._load_external_adapter("sample_adapter.py", "synthetic_test_adapter", Path(temp_dir))
            self.assertEqual(module.VALUE, "synthetic")

    def test_crawl_command_accepts_adapter_dir_without_changing_other_arguments(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(sys, "argv", [
                "novelscope-ingestion", "crawl-qidian", "--batch-key", "synthetic-batch",
                "--adapter-dir", temp_dir,
            ]), patch.object(cli, "run_qidian_crawl", return_value={"failed_rows": 0}) as run, patch("builtins.print"):
                self.assertEqual(cli.main(), 0)
        self.assertEqual(run.call_args.kwargs["batch_key"], "synthetic-batch")
        self.assertEqual(run.call_args.kwargs["limit"], 3)
        self.assertEqual(run.call_args.kwargs["adapter_dir"], Path(temp_dir))

    def test_cli_source_has_no_absolute_drive_path(self):
        source = Path(cli.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"[A-Za-z]:[\\/]")


if __name__ == "__main__":
    unittest.main()
