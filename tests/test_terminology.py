import unittest
from unittest.mock import patch
from rag.pipeline import rag_answer, match_entities
from rag.evidence_match import select_evidence
from rag.store import Hit

class TerminologyTests(unittest.TestCase):
    @patch("rag.pipeline._log")
    def test_kidney_colloquial_question_gets_useful_answer(self, log):
        for q in ("肾亏吃什么药", "肾虚吃什么药", "肾亏吃啥药"):
            with self.subTest(question=q):
                r = rag_answer(q)
                self.assertEqual(r["status"], "ok")
                self.assertTrue(r["citation"]["ok"])
                self.assertTrue(r["info_table"]["rows"])
                self.assertIn("辨证", r["answer"])
                self.assertIn("六味地黄丸", r["answer"])
                self.assertIn("请补充", r["answer"])
                self.assertNotIn("0.4克", r["answer"])

    def test_existing_corpus_alias_is_not_filtered_out(self):
        self.assertIn("心房颤动", match_entities("房颤吃什么药"))
        h = Hit(1,.9,{"doc_id":"心房颤动", "section":"常用药物"})
        self.assertEqual(select_evidence("房颤吃什么药", ["房颤"], [h])[0], [h])

    def test_natural_description_prefix_is_supported(self):
        h = Hit(1,.9,{"doc_id":"感冒", "section":"需要做的检查"})
        self.assertEqual(select_evidence("我得了感冒需要做什么检查", ["感冒"], [h])[0], [h])
