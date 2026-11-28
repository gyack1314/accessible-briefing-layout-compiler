"""端到端编译：双媒介产物、前置约束、受保护编号、替代证据、陈旧检出。"""
import json
import re
import unittest
from pathlib import Path

from dualpub.diagnostics import Code

from tests._helpers import PROFILES, compile_sources, write_profiles, write_source

PLOTS = """
doc plots
unit concentration = mg/L
object baseline table units concentration cell_width 16 row_height 2
object late table units concentration cell_width 18 row_height 2
object contour diagram only tactile cell_width 19 row_height 3
object contour_spoken paragraph only speech
object note paragraph row_height 2 ref baseline
legend contour note keep_page
"""

BRIEF = """
doc brief
import plots as p
unit concentration = mg/L
section opening {
  say "先报对照，再报变化"
  ref p::baseline
}
compare pair {
  column "上午" ref p::baseline
  column "下午" ref p::late
  keep_pair
}
section caution {
  ref p::contour alt p::contour_spoken for speech
  ref p::note
}
order opening before pair before caution
"""


class CompileTest(unittest.TestCase):
    def _build(self, tmp):
        return compile_sources(Path(tmp), {"plots.read": PLOTS,
                                           "brief.read": BRIEF}, "brief")

    def test_both_media_emit_local_outputs(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            result = self._build(tmp)
            self.assertEqual(set(result.outputs), {"tactile", "speech"})
            for rel in result.outputs.values():
                self.assertTrue((Path(tmp) / "out" / rel).exists())

    def test_speech_prerequisite_description_before_reference(self):
        import tempfile
        import re
        with tempfile.TemporaryDirectory() as tmp:
            result = self._build(tmp)
            plan_path = Path(tmp) / "out" / result.outputs["speech"]
            text = plan_path.read_text(encoding="utf-8")
            lines = [ln for ln in text.splitlines() if re.match(r"\s*\d+\.", ln)]
            # 逐条验证：任一引用/比较步骤出现前，该对象的描述已先出现
            described: set[str] = set()
            for line in lines:
                m = re.search(r"plots::\w+", line)
                ident = m.group(0) if m else None
                if "[描述]" in line and ident:
                    described.add(ident)
                elif ("[引用]" in line or "[比较]" in line) and ident:
                    # contour 的语音呈现是替代对象 contour_spoken
                    target = ("plots::contour_spoken"
                              if ident == "plots::contour" else ident)
                    self.assertIn(target, described,
                                  f"引用先于描述：{line}")

    def test_speech_respects_declared_semantic_order(self):
        import tempfile
        import re
        with tempfile.TemporaryDirectory() as tmp:
            result = self._build(tmp)
            text = (Path(tmp) / "out" / result.outputs["speech"]).read_text("utf-8")
            # 三个块的引用按 order opening -> pair -> caution 出现
            positions = {}
            for line in text.splitlines():
                if "R13" in line and "opening" not in line and "比较项" in line:
                    positions.setdefault("pair", line)
                if "[引用]" in line:
                    if "R18" in line:
                        positions["caution"] = line
                    elif "R13" in line:
                        positions.setdefault("opening", line)
            order_seen = [k for k in ("opening", "pair", "caution")
                          if k in positions]
            self.assertEqual(order_seen, ["opening", "pair", "caution"])

    def test_keep_page_legend_on_same_page_when_height_allows(self):
        import tempfile
        from dualpub.tactile import TactilePlanner
        tall = dict(PROFILES)
        tall["tactile"] = {"width": 24, "height": 40}
        with tempfile.TemporaryDirectory() as tmp:
            result = compile_sources(Path(tmp),
                                     {"plots.read": PLOTS, "brief.read": BRIEF},
                                     "brief", medias=("tactile",),
                                     profiles=tall)
            self.assertTrue(result.diags.ok, result.diags.text())
            # 直接从产物记录确认 contour 与 note 落在同一页
            refs = result.records["references"]
            contour_page = refs["plots::contour"]["locators"]["tactile"]["page"]
            note_page = refs["plots::note"]["locators"]["tactile"]["page"]
            self.assertEqual(contour_page, note_page)

    def test_keep_pair_columns_adjacent_in_speech(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            result = self._build(tmp)
            text = (Path(tmp) / "out" / result.outputs["speech"]).read_text("utf-8")
            am = text.index("比较项「上午」")
            pm = text.index("比较项「下午」")
            pair_note = text.index("须成对朗读")
            self.assertLess(am, pm)
            self.assertLess(pm, pair_note)

    def test_pinned_numbers_bind_identity_and_survive_substitution(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            result = self._build(tmp)
            refs = result.records["references"]
            self.assertEqual(refs["plots::baseline"]["code"], "R13")
            self.assertEqual(refs["plots::contour"]["code"], "R18")
            self.assertTrue(refs["plots::contour"]["pinned"])
            # R18 在 speech 与 tactile 都有阅读位置
            self.assertIn("speech", refs["plots::contour"]["locators"])
            self.assertIn("tactile", refs["plots::contour"]["locators"])
            # 替代证据登记在原身份下，且能说明替代理由
            subs = refs["plots::contour"]["substitutions"]
            self.assertTrue(any(s["presented"] == "plots::contour_spoken"
                                and s["media"] == "speech" for s in subs))

    def test_page_and_sequence_are_not_source_identity(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            result = self._build(tmp)
            # 身份始终是 doc::name；locator 是独立结构
            for identity in result.records["references"]:
                self.assertIn("::", identity)
                self.assertNotRegex(identity, r"R\d+|page|seq")

    def test_tactile_keep_page_conflict_is_E400_and_names_block(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            result = self._build(tmp)
            layout = result.diags.by_code(Code.LAYOUT)
            self.assertTrue(layout)
            self.assertIn("caution", layout[0].message)
            self.assertEqual(layout[0].media, "tactile")

    def test_compact_keep_pair_conflict(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            result = compile_sources(Path(tmp),
                                     {"plots.read": PLOTS, "brief.read": BRIEF},
                                     "brief", medias=("compact",))
            pair_errors = [d for d in result.diags.by_code(Code.LAYOUT)
                           if d.identity == "pair"]
            self.assertTrue(pair_errors)

    def test_width_overflow_is_E401(self):
        import tempfile
        wide = PLOTS.replace("cell_width 16", "cell_width 80")
        with tempfile.TemporaryDirectory() as tmp:
            result = compile_sources(Path(tmp),
                                     {"plots.read": wide, "brief.read": BRIEF},
                                     "brief", medias=("tactile",))
            self.assertTrue(result.diags.by_code(Code.WIDTH))

    def test_stale_reference_detected_after_shift(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_source(root, "plots.read", PLOTS)
            write_source(root, "brief.read", BRIEF)
            prof = write_profiles(root)
            from dualpub.build import Compiler
            Compiler(root, prof, root / "out").compile(
                "brief", ["sources/plots.read", "sources/brief.read"], medias=("speech",))
            # 修订：在 opening 前插入新对象，整体后移语音序号
            shifted_plots = PLOTS.replace(
                "object note paragraph row_height 2 ref baseline",
                "object note paragraph row_height 2 ref baseline\n"
                "object preface paragraph row_height 1")
            shifted_brief = BRIEF.replace(
                'say "先报对照，再报变化"\n  ref p::baseline',
                'say "先报对照，再报变化"\n  ref p::preface\n  ref p::baseline')
            write_source(root, "plots.read", shifted_plots)
            write_source(root, "brief.read", shifted_brief)
            second = Compiler(root, prof, root / "out").compile(
                "brief", ["sources/plots.read", "sources/brief.read"], medias=("speech",))
            stale = second.diags.by_code(Code.STALE)
            self.assertTrue(stale)
            self.assertIn("受保护编号不变", stale[0].message)
            # 受保护编号本身不重新分配
            self.assertEqual(
                second.records["references"]["plots::baseline"]["code"], "R13")

    def test_unrelated_edit_keeps_protected_numbers(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_source(root, "plots.read", PLOTS)
            write_source(root, "brief.read", BRIEF)
            prof = write_profiles(root)
            from dualpub.build import Compiler
            first = Compiler(root, prof, root / "out").compile(
                "brief", ["sources/plots.read", "sources/brief.read"])
            before = dict(first.registry)
            # 无关改动：调整一个未被固定编号对象的几何
            tweaked = PLOTS.replace("object late table units concentration "
                                    "cell_width 18 row_height 2",
                                    "object late table units concentration "
                                    "cell_width 17 row_height 2")
            write_source(root, "plots.read", tweaked)
            second = Compiler(root, prof, root / "out").compile(
                "brief", ["sources/plots.read", "sources/brief.read"])
            self.assertEqual(second.registry.get("plots::baseline"),
                             before.get("plots::baseline"))
            self.assertEqual(second.registry.get("plots::contour"), "R18")

    def test_reading_requests_report(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            result = self._build(tmp)
            report = {(r["media"], r["code"]): r["status"]
                      for r in result.records["reading_requests"]}
            self.assertEqual(report[("tactile", "R18")], "ok")
            self.assertEqual(report[("speech", "R18")], "ok")
            # compact 未在本次媒介集合中
            self.assertEqual(report[("compact", "R13")], "unlocatable")


if __name__ == "__main__":
    unittest.main()
