"""命令行入口的子进程级测试：compile/locate/trace 都能本地核对。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests._helpers import PROFILES, write_profiles, write_source  # noqa: E402

ENTRY = "compile.py"

PLOTS = """
doc plots
unit concentration = mg/L
object baseline table units concentration cell_width 16 row_height 2
object contour diagram only tactile cell_width 19 row_height 3
object contour_spoken paragraph only speech
"""

BRIEF = """
doc brief
import plots as p
section opening {
  ref p::contour alt p::contour_spoken for speech
  ref p::baseline
}
order opening
"""


class CliTest(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run([sys.executable, str(ROOT / ENTRY), *args],
                              capture_output=True, text=True, encoding="utf-8")

    def test_compile_locate_trace_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_source(root, "plots.read", PLOTS)
            write_source(root, "brief.read", BRIEF)
            prof = write_profiles(root)
            out = root / "out"
            r = self._run("compile", str(root), str(prof), str(out), "brief",
                          "--sources", "sources/plots.read",
                          "sources/brief.read",
                          "--media", "tactile", "speech")
            self.assertIn("build_id", r.stdout)

            # 受保护编号 R18 在两个媒介都能定位
            r = self._run("locate", str(out), "R18")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("speech", r.stdout)
            self.assertIn("tactile", r.stdout)
            self.assertIn("受保护编号", r.stdout)

            # trace 能从任一表示回溯原声明和替代理由
            r = self._run("trace", str(out), "plots::contour")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("contour_spoken", r.stdout)
            self.assertIn("替代表达", r.stdout)

    def test_compile_returns_nonzero_on_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_source(root, "bad.read",
                         "doc bad\nobject a paragraph ref b\n"
                         "object b paragraph ref a\n")
            prof = write_profiles(root)
            out = root / "out"
            r = self._run("compile", str(root), str(prof), str(out), "bad",
                          "--sources", "sources/bad.read", "--media", "speech")
            self.assertEqual(r.returncode, 2)
            self.assertIn("E200", r.stderr)


if __name__ == "__main__":
    unittest.main()
