import unittest
from unittest.mock import patch
from tools.seed_data import DISEASES
from rag.pipeline import rag_answer
from rag.question_parts import question_intent
from rag.evidence_match import select_evidence
from rag.store import Hit

class CommonTests(unittest.TestCase):
    @patch("rag.pipeline._log")
    def test_common_sexual_health_questions_are_answered(self, log):
        for q in ("阳痿怎么办", "阳痿怎么治疗", "勃起功能障碍怎么处理", "硬不起来怎么办", "早泄怎么办", "射精过快怎么缓解", "阳痿吃什么药"):
            with self.subTest(question=q):
                r = rag_answer(q)
                self.assertEqual(r["status"], "ok")
                self.assertEqual(r["retrieval_mode"], "common_guidance")
                self.assertTrue(r["citation"]["ok"])
                self.assertTrue(r["info_table"]["rows"])
                self.assertNotIn("0.4克", r["answer"])
                self.assertNotIn("没有能直接回答", r["answer"])

    def test_corpus_wide_common_treatment_wordings(self):
        for row in DISEASES:
            hit = Hit(1,.9,{"doc_id": row["name"], "section":"治疗方案"})
            for suffix in ("怎么办", "怎么处理", "怎样缓解", "咋办"):
                q = row["name"] + suffix
                with self.subTest(question=q):
                    self.assertEqual(question_intent(q), "治疗")
                    self.assertEqual(select_evidence(q,[row["name"]],[hit])[0], [hit])

    def test_cold_does_not_include_flu_or_subtype(self):
        from rag.terminology import canonical
        self.assertEqual(canonical("感冒"), "感冒")
        hits = [Hit(1,.9,{"doc_id":"感冒", "section":"治疗方案"}), Hit(2,.9,{"doc_id":"流行性感冒", "section":"治疗方案", "text":"问：流行性感冒怎么治疗？答：测试"})]
        self.assertEqual(select_evidence("感冒怎么办", ["感冒"], hits)[0], [hits[0]])

    @patch("rag.pipeline._log")
    def test_unknown_product_does_not_get_ed_drugs(self, log):
        from rag.common_guidance import common_guidance
        self.assertIsNone(common_guidance("猪骨可以入药吗", "用药"))
        self.assertIsNone(common_guidance("西地那非多少钱", ""))
