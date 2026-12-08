import unittest
from unittest.mock import patch
from rag.pipeline import rag_answer
from rag.info_table import build_info_table

class InfoTableTests(unittest.TestCase):
    @patch("rag.pipeline._log")
    def test_expanded_drug_answer_has_cited_table(self, log):
        r = rag_answer("芬必得有什么作用")
        self.assertTrue(r["citation"]["ok"])
        self.assertGreaterEqual(len(r["info_table"]["rows"]), 7)
        self.assertTrue(r["info_table"]["temporary"])
        for row in r["info_table"]["rows"]:
            self.assertTrue(row["evidence_numbers"])
            self.assertTrue(all(1 <= n <= len(r["evidence"]) for n in row["evidence_numbers"]))
        self.assertNotIn("以上仅供参考", str(r["info_table"]))

    @patch("rag.pipeline._log")
    def test_brand_company_and_course_are_separate_fields(self, log):
        for q in ("芬必得", "芬必得有什么作用", "芬必得是什么药", "芬必得吃几天", "芬必得是哪个公司", "芬必得疗程是多久"):
            with self.subTest(question=q):
                r = rag_answer(q)
                self.assertEqual(r["status"], "ok")
                self.assertTrue(r["citation"]["ok"])
                rows = {row["field"]: row["value"] for row in r["info_table"]["rows"]}
                self.assertIn("芬必得", rows["品牌名称"])
                self.assertIn("中美天津史克制药有限公司", rows["生产企业"])
                self.assertIn("布洛芬缓释胶囊", rows["药品通用名"])
                self.assertIn("5天", rows["疗程与使用时长"])
                self.assertIn("3天", rows["疗程与使用时长"])
                self.assertIn("自我用药", rows["疗程与使用时长"])

    def test_unverified_brand_is_not_assigned_a_company(self):
        from rag.drug_labels import verified_purpose
        self.assertIsNone(verified_purpose("未知品牌"))
        self.assertIsNone(verified_purpose("芬必得酚咖片"))

    def test_only_cited_answer_facts_are_extracted(self):
        evidence = [{"source":"A", "text":"未使用的证据不应进入表格。"}]
        table = build_info_table("未经引用的信息。实际回答中的事实。[1]", evidence, "ok")
        self.assertEqual(len(table["rows"]), 1)
        self.assertEqual(table["rows"][0]["value"], "实际回答中的事实。")
        self.assertEqual(build_info_table("拒答", evidence, "empty")["rows"], [])
        self.assertEqual(build_info_table("无效引用[9]。", evidence, "ok")["rows"], [])
