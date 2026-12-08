import unittest
import re
from unittest.mock import patch

from rag.pipeline import rag_answer
from rag.store import Hit
from config import SAFETY_NOTE


class CompoundAnswerTests(unittest.TestCase):
    @patch("rag.pipeline._log")
    def test_migraine_medication_matches_single_question(self, _log):
        single = rag_answer("偏头痛吃什么药")
        combined = rag_answer("偏头痛挂什么科、吃什么药")

        department, medication = combined["subquestions"]
        self.assertEqual((department["status"], medication["status"]), ("ok", "ok"))
        self.assertEqual(re.sub(r"\[(\d+)\]", lambda m: f"[{int(m[1])-1}]", medication["answer"]), single["answer"].removesuffix("\n\n" + SAFETY_NOTE).strip())
        self.assertEqual(combined["evidence"][1:], single["evidence"])
        self.assertTrue(combined["citation"]["ok"])

    @patch("rag.pipeline._log")
    @patch("rag.pipeline.llm.generate")
    @patch("rag.pipeline.embed.encode_query")
    @patch("rag.pipeline.get_store")
    def test_medication_outside_verified_guides_runs_retrieval(self, get_store, encode, generate, _log):
        get_store.return_value.hybrid_search.return_value = (
            [Hit(123, 0.9, {"doc_id": "测试病", "section": "就医治疗药物", "text": "用于检索回归测试。"})], "vector",
        )
        generate.return_value = "已收到测试资料并完成处理[1]。"

        result = rag_answer("测试病挂什么科、吃什么药")

        self.assertEqual([part["status"] for part in result["subquestions"]], ["ok", "ok"])
        self.assertEqual(generate.call_args_list[1].args[0], "测试病吃什么药")
        self.assertEqual(encode.call_count, 2)
        self.assertEqual(result["citation"]["citations"], [1, 2])
