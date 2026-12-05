import os
import subprocess
import sys
import unittest
from pathlib import Path

from scripts._common.project_paths import PROJECT_ROOT, find_project_root
sys.path.insert(0, str(PROJECT_ROOT))


class ProjectPathsTests(unittest.TestCase):
    def test_finds_root_from_repo_root_subdirectory_and_external_cwd(self):
        expected = Path(__file__).resolve().parents[2]
        self.assertEqual(PROJECT_ROOT, expected)
        self.assertEqual(find_project_root(expected), expected)
        self.assertEqual(find_project_root(expected / "scripts" / "database" / "migration"), expected)
        code = "from scripts._common.project_paths import PROJECT_ROOT; print(PROJECT_ROOT)"
        env = dict(os.environ)
        env["PYTHONPATH"] = str(expected)
        result = subprocess.run([sys.executable, "-c", code], cwd=Path(sys.executable).parent,
                                env=env, check=True, capture_output=True, text=True)
        self.assertEqual(Path(result.stdout.strip()), expected)


if __name__ == "__main__":
    unittest.main()

