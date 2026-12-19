"""Smoke tests for bin/iwq-dispatch CLI."""

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIN = str(ROOT / "bin" / "iwq-dispatch")


class DispatcherCliSmokeTest(unittest.TestCase):
    def test_help_and_doctor(self) -> None:
        r_help = subprocess.run([BIN, "--help"], text=True, capture_output=True, check=False)
        self.assertEqual(r_help.returncode, 0, r_help.stderr)
        self.assertIn("render-playbook", r_help.stdout)

        r_doc = subprocess.run(
            [BIN, "doctor", "--iwq-url", "http://127.0.0.1:1", "--json"],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(r_doc.returncode, 0, r_doc.stderr)
        data = json.loads(r_doc.stdout)
        self.assertIn("tools", data)
        self.assertIn("bilterm", data["tools"])


if __name__ == "__main__":
    unittest.main()
