import unittest
from unittest.mock import patch

from rag.pipeline import rag_answer
from rag.product_catalog import PRODUCTS, clean_name
from tools.audit_product_graph import audit


class ProductCatalogTests(unittest.TestCase):
    @patch("rag.pipeline._log")
    def test_each_disease_and_alias_returns_its_labeled_product(self, _log):
        for product in PRODUCTS:
            for disease, aliases in product["diseases"].items():
                for name in (disease, *aliases, product["brand"], product["drug"]):
                    with self.subTest(name=name):
                        result = rag_answer(name + "的说明书和每天用量")
                        self.assertEqual(result["retrieval_mode"], "product_catalog")
                        self.assertTrue(result["citation"]["ok"])
                        self.assertIn(product["manufacturer"], result["answer"])
                        self.assertIn(product["brand"], result["answer"])
                        self.assertIn(product["spec"], result["answer"])
                        self.assertEqual(result["evidence"][0]["source_url"], product["url"])

    @patch("rag.pipeline._log")
    def test_age_limits_and_product_identity(self, _log):
        for q, expected, excluded in (
            ("5岁儿童息斯敏说明书用量", "安全性和疗效尚未确定", "每日共5毫克"),
            ("8岁儿童体重30公斤息斯敏说明书", "≤30公斤", "每日共10毫克"),
            ("8岁儿童体重31公斤息斯敏说明书", "每日共10毫克", "每日共5毫克"),
            ("12岁息斯敏每日用量", "分组交界", "每日共10毫克"),
            ("5岁杜密克每天用量", "咨询医师", "30毫升"),
            ("老年人高血压吃什么药", "2.5毫克", "每日上限10毫克"),
            ("15岁捷诺维每天吃多少", "尚未确定", "即每日100毫克"),
        ):
            with self.subTest(q=q):
                r = rag_answer(q)
                self.assertEqual(r["status"], "ok")
                self.assertIn(expected, r["answer"])
                self.assertNotIn(excluded, r["answer"])
        for q in ("糖尿病用什么药", "泰诺林混悬液用量", "络活喜15mg说明书", "息斯敏和其他药一起用的剂量"):
            self.assertEqual(rag_answer(q)["status"], "clarify", q)
        self.assertEqual(rag_answer("儿童持续高热抽搐，泰诺林说明书用量")["status"], "safety")

    def test_graph_and_pinned_documents(self):
        self.assertEqual(audit()["issues"], [])
        for invalid in (" ", "疼痛??", "头****疼", "\ufffd", "null"):
            with self.assertRaises(ValueError):
                clean_name(invalid)
