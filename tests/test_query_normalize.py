import unittest
from unittest.mock import patch
from rag.query_normalize import normalize_question, PHRASES
from rag.pipeline import rag_answer

class ColloquialTests(unittest.TestCase):
    def test_each_dictionary_phrase(self):
        for source, target in PHRASES.items():
            with self.subTest(phrase=source):
                self.assertEqual(normalize_question(source)[0], target)

    def test_preserves_negation_numbers_and_does_not_diagnose(self):
        text, _ = normalize_question("我30岁,没发烧,肚子疼3天,吃了0.25g的药")
        for value in ("30岁", "没发热", "腹痛3天", "0.25g"):
            self.assertIn(value, text)
        self.assertNotIn("胃炎", text)
        self.assertEqual(normalize_question("阿莫西淋有啥用")[0], "阿莫西淋有什么作用")
        self.assertIn("持续", normalize_question("持续发烧")[0])

    @patch("rag.pipeline._log")
    def test_routes_and_retains_original(self, log):
        cases = (("医生您好，偏头痛挂啥科呀？", "偏头痛挂什么科?"),
                 ("脑袋疼吃点啥药", "头痛吃什么药"),
                 ("肾亏吃啥药", "肾亏吃什么药"),
                 ("硬不起来咋整", "硬不起来怎么办"))
        for q, normalized in cases:
            with self.subTest(question=q):
                r = rag_answer(q)
                self.assertEqual(r["status"], "ok")
                self.assertEqual(r["query_understanding"]["original"], q)
                self.assertEqual(r["query_understanding"]["normalized"], normalized)
                self.assertTrue(r["query_understanding"]["changed"])

    @patch("rag.pipeline._log")
    def test_colloquial_severe_breathing_remains_safety(self, log):
        r = rag_answer("喘不上气咋办")
        self.assertEqual(r["status"], "safety")
        self.assertIn("呼吸困难", r["risk_words"])

    @patch("rag.pipeline._log")
    def test_compound_colloquial_question(self, log):
        r = rag_answer("偏头痛挂啥科、吃啥药")
        self.assertEqual(r["retrieval_mode"], "multi_question")
        self.assertEqual(len(r["subquestions"]), 2)
        self.assertTrue(all(p["status"] == "ok" for p in r["subquestions"]))
