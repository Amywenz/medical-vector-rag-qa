import unittest
from unittest.mock import patch
from rag.pipeline import rag_answer
from rag.dosage_reference import dosage_reference

class DoseTests(unittest.TestCase):
    @patch("rag.pipeline._log")
    def test_actual_question(self, log):
        r = rag_answer("阿莫西林胶囊的常规成人用法用量是多少？")
        self.assertEqual(r["retrieval_mode"], "dosage_reference")
        self.assertTrue(r["citation"]["ok"])
        for word in ("0.5克", "6～8小时", "4克", "上限不是建议服用量"):
            self.assertIn(word, r["answer"])
        self.assertNotIn("较低剂量", r["answer"])
        self.assertTrue(r["info_table"]["rows"])

    def test_does_not_cross_formulation_or_special_population(self):
        self.assertIsNone(dosage_reference("阿莫西林克拉维酸胶囊成人用量"))
        self.assertIsNone(dosage_reference("阿莫西林颗粒用量"))
        self.assertEqual(dosage_reference("5岁阿莫西林用量")[0], "clarify")
        self.assertEqual(dosage_reference("肾功能异常阿莫西林成人用量")[0], "clarify")
