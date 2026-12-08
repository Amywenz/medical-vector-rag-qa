import unittest
from unittest.mock import patch
from rag.pipeline import rag_answer
from rag.medication_advice import medication_card

class MedicationTests(unittest.TestCase):
    @patch("rag.pipeline._log")
    def test_adult_card_and_table(self, log):
        r = rag_answer("30岁头痛吃什么药")
        self.assertEqual(r["status"], "ok")
        self.assertTrue(r["citation"]["ok"])
        for value in ("芬必得", "中美天津史克", "0.4克", "每日2粒", "0.8克", "5天", "3天"):
            self.assertIn(value, r["answer"])
        fields = {row["field"] for row in r["info_table"]["rows"]}
        self.assertTrue({"成人用量", "规格限定", "年龄说明", "疗程与使用时长"} <= fields)

    def test_minor_does_not_get_adult_dose(self):
        for age in (5, 12, 17):
            result = medication_card(f"{age}岁头痛吃什么药", "用药")
            self.assertEqual(result[0], "clarify")
            self.assertNotIn("0.8克", result[1])
            self.assertIn("体重", result[1])

    def test_older_adult_has_no_automatic_dose(self):
        result = medication_card("70岁牙痛吃什么药", "用药")
        self.assertNotIn("每日2粒", result[1])
        self.assertIn("高龄用药", result[1])

    def test_unrelated_or_high_risk_does_not_use_card(self):
        self.assertIsNone(medication_card("咳嗽吃什么药", "用药"))
        self.assertIsNone(medication_card("头痛是什么原因", "原因"))
        with patch("rag.pipeline._log"):
            self.assertEqual(rag_answer("剧烈头痛吃什么药")["status"], "safety")
