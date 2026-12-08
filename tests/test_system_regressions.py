import unittest
from unittest.mock import patch
from rag.pipeline import rag_answer
from rag.query_normalize import normalize_question
from rag.drug_labels import purpose_subject
from rag.relations import find_relations
from tools.seed_data import DISEASES
from tools.gen_corpus import faq_cards

class ArchitectureTests(unittest.TestCase):
    @patch("rag.pipeline._log")
    def test_screenshot_questions_and_equivalent_wordings(self, log):
        for q in ("头痛吃是什么药","头晕吃是什么药","膝盖摔伤挂什么科","头晕吃啥药","膝盖扭伤挂啥科"):
            with self.subTest(q=q):
                r=rag_answer(q)
                self.assertEqual(r["status"],"ok")
                self.assertTrue(r["citation"]["ok"])
                self.assertNotIn("无法确认你指的是哪种产品",r["answer"])
                self.assertTrue(r["info_table"]["rows"])
        self.assertIsNone(purpose_subject("头痛吃是什么药"))
        self.assertEqual(purpose_subject("芬必得是什么药"),"芬必得")

    def test_department_relations_and_faqs_for_all_diseases(self):
        for row in DISEASES:
            with self.subTest(name=row["name"]):
                matches=find_relations(row["name"])
                self.assertTrue(any(e["relation"]=="has_department" and e["tail"]["name"]==row["dept"]
                                   for m in matches for e in m["relations"]))
                dept=[a for q,a,sec in faq_cards(row) if "挂什么科" in q][0]
                self.assertIn(row["dept"],dept)
                self.assertNotIn("建议到"+row["name"]+"就诊",dept)

    @patch("rag.pipeline._log")
    def test_ambiguous_alias_does_not_choose_pediatric_disease(self, log):
        from rag.terminology import canonical
        self.assertEqual(canonical("特应性皮炎"), "特应性皮炎")
        r=rag_answer("特应性皮炎吃什么药")
        self.assertEqual(r["status"],"clarify")
        self.assertEqual(r["clarify_reason"],"ambiguous_age_related_alias")

    def test_prune_source_only_deletes_stale_ids(self):
        from unittest.mock import MagicMock
        from rag.store import QdrantStore
        st=object.__new__(QdrantStore)
        st.collection="test"
        st.client=MagicMock()
        st.client.scroll.side_effect=[([MagicMock(id=1), MagicMock(id=2)],None)]
        self.assertEqual(st.prune_source("unique.md","unique",{2}),1)
        args=st.client.delete.call_args.kwargs
        self.assertEqual(args["points_selector"].points,[1])
