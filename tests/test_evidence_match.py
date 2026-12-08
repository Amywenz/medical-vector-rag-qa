import unittest
from unittest.mock import patch
from rag.pipeline import rag_answer
from rag.store import Hit
from rag.evidence_match import select_evidence

class SubjectTests(unittest.TestCase):
    @patch("rag.pipeline._log")
    @patch("rag.pipeline.llm.generate")
    @patch("rag.pipeline.get_store")
    @patch("rag.pipeline.embed.encode_query", return_value=[])
    def test_high_score_wrong_subject_never_becomes_answer(self, enc, store, generate, log):
        store.return_value.hybrid_search.return_value = ([Hit(1,.99,{"doc_id":"疥疮", "section":"常用药物", "text":"临床上用于疥疮的药物。"}),
            Hit(2,.99,{"doc_id":"骨质疏松", "section":"常用药物", "text":"骨质疏松常用药物。"})], "vector")
        for q in ("蟑螂可以用什么药", "猪骨可以入药吗", "蚂蚁用什么药", "牛骨能入药吗"):
            with self.subTest(question=q):
                r = rag_answer(q)
                self.assertEqual(r["status"], "empty")
                self.assertFalse(r["evidence"])
                self.assertFalse(r["info_table"]["rows"])
        generate.assert_not_called()

    def test_same_entity_wrong_section_is_excluded(self):
        hits = [Hit(1,.99,{"doc_id":"感冒", "section":"症状"}), Hit(2,.8,{"doc_id":"感冒", "section":"预防措施"})]
        selected, topic = select_evidence("怎么预防感冒", ["感冒"], hits)
        self.assertEqual([h.id for h in selected], [2])

    def test_new_direct_subject_document_is_allowed(self):
        hit = Hit(1,.9,{"doc_id":"蟑螂", "section":"治疗用药"})
        self.assertEqual(select_evidence("蟑螂可以用什么药", [], [hit])[0], [hit])
