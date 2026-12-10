import json
import unittest
from pathlib import Path
from portfolio_demo.graph import audit


class GraphDemoTests(unittest.TestCase):
    def test_scenario(self):
        p = Path(__file__).resolve().parents[1] / 'portfolio_demo/scenario.json'
        result = audit(**json.loads(p.read_text(encoding='utf-8')))
        self.assertEqual(result['counts'], {'RAIZ_FUNCIONAL': 2, 'DEPENDENCIA_FUNCIONAL': 4,
                                           'REVISAR': 1, 'GRAFO_MORTO': 3})
        self.assertEqual(result['candidate_groups'], [['Legado A', 'Legado B'], ['Indicador Antigo']])
        self.assertFalse(result['deletion_performed'])

    def test_transitive(self):
        self.assertEqual(audit({'A':['B'], 'B':['C'], 'C':[]}, ['A'])['classification']['C'], 'DEPENDENCIA_FUNCIONAL')

    def test_protected(self):
        self.assertEqual(audit({'A':['B'], 'B':[]}, [], ['A'])['classification']['B'], 'DEPENDENCIA_FUNCIONAL')

    def test_review_chain(self):
        self.assertEqual(audit({'A':['B'], 'B':[]}, [], review=['A'])['counts']['REVISAR'], 2)

    def test_live_wins_review(self):
        self.assertEqual(audit({'A':['B'], 'B':[]}, ['A'], review=['B'])['classification']['B'], 'DEPENDENCIA_FUNCIONAL')

    def test_live_cycle(self):
        self.assertEqual(audit({'A':['B'], 'B':['A']}, ['A'])['counts']['GRAFO_MORTO'], 0)

    def test_dead_cycle(self):
        self.assertEqual(audit({'A':['B'], 'B':['A']}, [])['candidate_groups'], [['A','B']])

    def test_self_loop(self):
        self.assertEqual(audit({'A':['A']}, [])['candidate_groups'], [['A']])

    def test_unknown_dependency(self):
        with self.assertRaises(ValueError): audit({'A':['B']}, ['A'])

    def test_unknown_root(self):
        with self.assertRaises(ValueError): audit({'A':[]}, ['B'])

    def test_ambiguous(self):
        with self.assertRaises(ValueError): audit({'A':[], 'a':[]}, [])

    def test_empty(self):
        with self.assertRaises(ValueError): audit({}, [])

    def test_deterministic(self):
        self.assertEqual(audit({'A':['B'], 'B':[], 'C':[]}, ['A']),
                         audit({'C':[], 'B':[], 'A':['B']}, ['A']))

    def test_invalid_reference(self):
        with self.assertRaises(ValueError): audit({'A':[None]}, [])
