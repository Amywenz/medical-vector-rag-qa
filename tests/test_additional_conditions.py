import json
import unittest
from unittest.mock import patch

from config import ROOT, CORPUS_DIR
from rag.condition_catalog import CONDITIONS
from rag.pipeline import rag_answer
from rag.relations import find_relations
from rag.chunk import split_and_tag


class AdditionalConditionTests(unittest.TestCase):
    @patch('rag.pipeline._log')
    def test_one_hundred_new_records_work_through_normal_entry(self, _log):
        baseline = json.loads((ROOT/'evidence/common-conditions-baseline.json').read_text(encoding='utf-8'))
        previous = {n for r in baseline for n in [r['name'], *r['aliases']]}
        self.assertEqual(len(CONDITIONS), 100)
        self.assertFalse(previous.intersection(r['name'] for r in CONDITIONS))
        for row in CONDITIONS:
            with self.subTest(name=row['name']):
                for name in [row['name'], *row['aliases']]:
                    self.assertTrue(find_relations(name))
                    result = rag_answer(name+'怎么办')
                    self.assertIn(result['status'], ('ok','safety'))
                    if result['status'] == 'ok':
                        self.assertTrue(result['citation']['ok'])
                        self.assertEqual(result['evidence'][0]['source_url'], row['source_url'])
                chunks = split_and_tag(CORPUS_DIR/row['source'])
                self.assertTrue(chunks)
                self.assertTrue(all(c['source_url'] == row['source_url'] for c in chunks))

    @patch('rag.pipeline._log')
    def test_named_everyday_questions_and_unknown_product_doses(self, _log):
        for q in ('腹泻怎么办','拉肚子吃什么药','小腿抽筋怎么办','腿抽筋吃什么药','灰指甲每日用量'):
            result = rag_answer(q)
            self.assertEqual(result['status'], 'ok')
            self.assertTrue(result['citation']['ok'])
        result = rag_answer('灰指甲每日用量')
        self.assertIn('需核验', result['answer'])
        self.assertIn('生产企业', result['answer'])
