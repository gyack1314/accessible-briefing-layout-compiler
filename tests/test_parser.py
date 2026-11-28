"""解析器与源语言要素测试。"""
import unittest

from tests._helpers import analyze, codes


PARSER_FIXTURE = {
    "plots.read": """
doc plots
unit concentration = mg/L
object baseline table units concentration cell_width 16 row_height 2
object late table units concentration cell_width 18 row_height 2
object contour diagram only tactile cell_width 19 row_height 3
object note paragraph row_height 2 ref baseline
legend contour note keep_page
""",
    "brief.read": """
doc brief
import plots as p
section opening {
  say "先报对照，再报变化"
  ref p::baseline
}
compare pair {
  column "上午" ref p::baseline
  column "下午" ref p::late
  keep_pair
}
order opening before pair
""",
}


class ParserTest(unittest.TestCase):
    def test_parses_named_objects_with_units_and_geometry(self):
        docs, diags = analyze(PARSER_FIXTURE)
        self.assertTrue(diags.ok, diags.text())
        plots = docs["plots"]
        baseline = plots.objects["baseline"]
        self.assertEqual(baseline.unit, "concentration")
        self.assertEqual(baseline.cell_width, 16)
        self.assertEqual(baseline.row_height, 2)
        self.assertEqual(plots.units["concentration"], "mg/L")
        contour = plots.objects["contour"]
        self.assertEqual(contour.only, "tactile")

    def test_parses_sections_compares_legend_and_order(self):
        docs, _ = analyze(PARSER_FIXTURE)
        brief = docs["brief"]
        self.assertEqual(brief.imports, {"p": "plots"})
        opening, pair = brief.blocks
        self.assertEqual(opening.says[0][0], "先报对照，再报变化")
        self.assertEqual(opening.refs[0].target, "p::baseline")
        self.assertEqual(pair.kind, "compare")
        self.assertTrue(pair.keep_pair)
        self.assertEqual([c[0] for c in pair.columns], ["上午", "下午"])
        self.assertEqual(brief.order, ["opening", "pair"])
        legend = docs["plots"].legends[0]
        self.assertEqual((legend.a, legend.b), ("contour", "note"))
        self.assertTrue(legend.keep_page)

    def test_single_line_block_is_parsed(self):
        docs, diags = analyze({"d.read": "doc d\nsection s { ref x }\norder s\n"})
        # x 不存在应报 E102，证明单行块内容没有被丢弃
        self.assertIn("E102", codes(diags))

    def test_alt_clause_parsed(self):
        text = ("doc d\n"
                "object a diagram only tactile\n"
                "object b paragraph only speech\n"
                "section s { ref a alt b for speech }\norder s\n")
        docs, diags = analyze({"d.read": text}, medias=("speech", "tactile"))
        ref = docs["d"].blocks[0].refs[0]
        self.assertEqual(ref.alt, "b")
        self.assertEqual(ref.alt_media, "speech")
        self.assertTrue(diags.ok, diags.text())


if __name__ == "__main__":
    unittest.main()
