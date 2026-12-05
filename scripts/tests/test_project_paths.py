import os
import json
import subprocess
import sys
import unittest
from pathlib import Path

from scripts._common.project_paths import PROJECT_ROOT, find_project_root
sys.path.insert(0, str(PROJECT_ROOT))
from novelscope_paths import (
    BACKEND_ROOT,
    CLASSIFICATION_RESOURCE_DIR,
    PROJECT_ROOT as PATHS_PROJECT_ROOT,
    classification_resource_path,
    find_project_root as find_paths_project_root,
)


class ProjectPathsTests(unittest.TestCase):
    def test_finds_root_from_repo_root_subdirectory_and_external_cwd(self):
        expected = Path(__file__).resolve().parents[2]
        self.assertEqual(PROJECT_ROOT, expected)
        self.assertEqual(find_project_root(expected), expected)
        self.assertEqual(find_project_root(expected / "scripts" / "database" / "migration"), expected)
        self.assertEqual(PATHS_PROJECT_ROOT, expected)
        self.assertEqual(find_paths_project_root(expected / "scripts" / "startup"), expected)
        self.assertEqual(BACKEND_ROOT, expected / "backend")
        self.assertEqual(CLASSIFICATION_RESOURCE_DIR, expected / "backend" / "resources" / "classification")
        self.assertEqual(classification_resource_path("classification_dictionary.json"),
                         expected / "backend" / "resources" / "classification" / "classification_dictionary.json")
        self.assertEqual(find_project_root(expected / "scripts" / "_common" / "project_paths.py"), expected)
        code = (
            "from scripts._common.project_paths import PROJECT_ROOT as SCRIPT_ROOT; "
            "from novelscope_paths import PROJECT_ROOT, BACKEND_ROOT, CLASSIFICATION_RESOURCE_DIR; "
            "from novelscope_paths import classification_resource_path; import json; "
            "print(SCRIPT_ROOT); print(PROJECT_ROOT); print(BACKEND_ROOT); print(CLASSIFICATION_RESOURCE_DIR); "
            "[json.loads(classification_resource_path(n).read_text(encoding='utf-8')) for n in "
            "('classification_dictionary.json','unified_subcategory_mapping_all_channels_v1.json')]; "
            "print(classification_resource_path('classification_dictionary.json')); "
            "print(classification_resource_path('unified_subcategory_mapping_all_channels_v1.json'))"
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = str(expected)
        result = subprocess.run([sys.executable, "-c", code], cwd=Path(sys.executable).parent,
                                env=env, check=True, capture_output=True, text=True)
        values = [Path(line) for line in result.stdout.splitlines()]
        self.assertEqual(values, [
            expected,
            expected,
            expected / "backend",
            expected / "backend" / "resources" / "classification",
            expected / "backend" / "resources" / "classification" / "classification_dictionary.json",
            expected / "backend" / "resources" / "classification" / "unified_subcategory_mapping_all_channels_v1.json",
        ])

    def test_classification_resources_resolve_in_canonical_layout_and_parse(self):
        expected = Path(__file__).resolve().parents[2]
        names = (
            "classification_dictionary.json",
            "unified_subcategory_mapping_all_channels_v1.json",
        )
        for name in names:
            path = classification_resource_path(name)
            self.assertEqual(path, expected / "backend" / "resources" / "classification" / name)
            self.assertTrue(path.is_file())
            self.assertIsNotNone(json.loads(path.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()

