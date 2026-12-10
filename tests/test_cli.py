import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples" / "screenshot.png"


class CommandLineTests(unittest.TestCase):
    def cli(self, *args):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, "-m", "killer_sudoku", *map(str, args)],
                              capture_output=True, encoding="utf-8", env=env, timeout=60)

    def test_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "answer.png"
            result = self.cli("solve", SOURCE, "-o", target)
            self.assertEqual(result.returncode, 0, result.stderr)
            with Image.open(target) as image:
                self.assertEqual(image.size, (1044, 1044))
                self.assertEqual(image.format, "PNG")

    def test_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "answer.json"
            result = self.cli("solve", SOURCE, "-o", target)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(target.read_text()), json.loads(SOURCE.with_suffix(".json").read_text()))

    def test_reject_overwriting_input(self):
        result = self.cli("solve", SOURCE, "-o", SOURCE)
        self.assertEqual(result.returncode, 1)
        self.assertIn("отличный", result.stderr)

    def test_failed_solve_keeps_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "empty.png", Path(tmp) / "answer.png"
            Image.new("L", (100, 100), "white").save(source)
            target.write_bytes(b"previous output")
            result = self.cli("solve", source, "-o", target)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(target.read_bytes(), b"previous output")

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.cli("solve", Path(tmp) / "missing.png")
            self.assertEqual(result.returncode, 1)
            self.assertIn("не найден", result.stderr)
