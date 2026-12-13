"""scripts/render_email.py: the daily email links to the record and the macro page."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class RenderEmailTests(unittest.TestCase):
    def test_links_to_dashboard_and_macro_page(self):
        pub = {"kind": "public-daily", "schema_version": 2, "date": "2026-12-14", "result": "NO_TRADE",
               "macro": {"R": 3, "restricted": True, "score_threshold": 80}, "candidates_examined": 5}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(pub, f)
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "render_email.py"), f.name,
                              "https://example.test/"], capture_output=True, text=True, check=True)
        page = json.loads(out.stdout)["html"]
        self.assertIn('href="https://example.test/dashboard"', page)
        self.assertIn('href="https://example.test/macro"', page)


if __name__ == "__main__":
    unittest.main()
