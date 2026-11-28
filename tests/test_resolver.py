"""引用解析、可见作用域、替代与三类来源诊断测试。"""
import unittest

from dualpub.diagnostics import Code

from tests._helpers import analyze, codes


class ResolverTest(unittest.TestCase):
    def test_unavailable_without_alt_is_E100(self):
        text = ("doc d\n"
                "object hidden diagram only tactile\n"
                "section s { ref hidden }\norder s\n")
        _, diags = analyze({"d.read": text}, medias=("speech",))
        self.assertEqual(codes(diags), {"E100"})
        diag = diags.by_code(Code.UNAVAILABLE)[0]
        self.assertEqual(diag.media, "speech")
        self.assertEqual(diag.identity, "d::hidden")

    def test_alt_itself_unreadable_is_E101(self):
        text = ("doc d\n"
                "object main diagram only tactile\n"
                "object sub diagram only tactile\n"
                "section s { ref main alt sub for speech }\norder s\n")
        _, diags = analyze({"d.read": text}, medias=("speech",))
        self.assertIn("E101", codes(diags))
        self.assertNotIn("E100", codes(diags))

    def test_valid_alt_resolves_to_substitute(self):
        text = ("doc d\n"
                "object main diagram only tactile\n"
                "object sub paragraph only speech\n"
                "section s { ref main alt sub for speech }\norder s\n")
        _, diags = analyze({"d.read": text}, medias=("speech", "tactile"))
        self.assertTrue(diags.ok, diags.text())

    def test_reference_cycle_is_E200(self):
        text = ("doc d\n"
                "object a paragraph ref b\n"
                "object b paragraph ref a\n")
        _, diags = analyze({"d.read": text})
        self.assertIn("E200", codes(diags))
        cycle = diags.by_code(Code.CYCLE)[0]
        chain = cycle.detail["chain"]
        # 环回到起点：最后一个节点等于第一个节点
        self.assertEqual(chain[0], chain[-1])
        self.assertEqual(chain[:2], ["d::a", "d::b"])

    def test_two_visible_same_names_is_E300(self):
        text = ("doc d\n"
                "object thing paragraph\n"
                "object thing paragraph\n")
        _, diags = analyze({"d.read": text})
        self.assertIn("E300", codes(diags))

    def test_unresolved_name_is_E102(self):
        text = "doc d\nsection s { ref ghost }\norder s\n"
        _, diags = analyze({"d.read": text})
        self.assertIn("E102", codes(diags))

    def test_cross_document_import_resolves(self):
        files = {
            "p.read": "doc p\nobject o paragraph\n",
            "b.read": "doc b\nimport p as x\nsection s { ref x::o }\norder s\n",
        }
        docs, diags = analyze(files)
        self.assertTrue(diags.ok, diags.text())
        self.assertEqual(docs["b"].imports["x"], "p")

    def test_unknown_unit_is_E103(self):
        text = "doc d\nobject o table units missing\n"
        _, diags = analyze({"d.read": text})
        self.assertIn("E103", codes(diags))

    def test_same_name_disjoint_visibility_is_not_dupname(self):
        # 一个 only tactile、一个 only speech，没有共同可见媒介
        text = ("doc d\n"
                "object thing diagram only tactile\n"
                "object thing paragraph only speech\n")
        _, diags = analyze({"d.read": text})
        self.assertNotIn("E300", codes(diags))


if __name__ == "__main__":
    unittest.main()
