import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from memory import Memory
from beliefs import Beliefs


def candidate(position='La memoria contribuye a la identidad.', decision='proponer', ids=None):
    return {'decision': decision, 'position': position, 'reason': 'La continuidad narrativa aporta contexto.',
            'uncertainty': 'Puede haber continuidad sin recuerdos.', 'confidence': 'media', 'memory_ids': ids or []}


class BeliefTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'memory.db'
        self.memory = Memory(self.path)
        self.mid = self.memory.remember('semantica', 'Glen declaró: «Mi animal favorito es el cuervo.»')
        self.memory.save_turn('Creo que la memoria es importante.', 'Es una postura posible.')
        self.beliefs = Beliefs(self.memory.connection)

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()

    def test_pending_approval_persistence(self):
        bid = self.beliefs.propose('Identidad', candidate(), [], [])
        self.assertEqual(self.beliefs.relevant('identidad'), [])
        self.assertEqual(self.beliefs.list(pending=True)[0]['id'], bid)
        self.beliefs.review(bid, True)
        self.memory.close()
        self.memory = Memory(self.path)
        self.beliefs = Beliefs(self.memory.connection)
        self.assertEqual(self.beliefs.relevant('identidad')[0]['id'], bid)
        self.assertEqual(self.memory.search('cuervo')[0]['id'], self.mid)
        self.assertEqual(len(self.memory.recall()), 2)

    def test_revision_reject_question_and_history(self):
        first = self.beliefs.propose('Identidad', candidate(), [], [])
        self.beliefs.review(first, True)
        second = self.beliefs.propose('identidad', candidate('La identidad puede persistir sin memoria.'), [], [])
        self.beliefs.review(second, False)
        self.assertEqual(self.beliefs.relevant('identidad')[0]['id'], first)
        self.beliefs.question(first)
        self.assertEqual(self.beliefs.relevant('identidad'), [])
        third = self.beliefs.propose('IDENTIDAD', candidate('Hay continuidad funcional.'), [], [])
        self.beliefs.review(third, True)
        history = {r['id']: r for r in self.beliefs.list(history=True)}
        self.assertEqual(history[first]['status'], 'superseded')
        self.assertEqual(history[first]['superseded_by'], third)
        self.assertEqual(history[second]['status'], 'rejected')
        self.assertEqual(history[third]['previous_id'], first)

    def test_abstention_invalid_evidence_and_duplicate(self):
        self.assertIsNone(self.beliefs.propose('Identidad', candidate('', 'abstenerse'), [], []))
        with self.assertRaises(ValueError):
            self.beliefs.propose('Identidad', candidate(ids=[999]), [], [])
        self.beliefs.propose('Identidad', candidate(), [], [])
        with self.assertRaises(ValueError):
            self.beliefs.propose('Identidad', candidate(), [], [])

    def test_mocked_ollama(self):
        engine = SimpleNamespace(model='qwen3.5:4b', url='http://localhost:11434/api/chat')
        data = candidate(ids=[self.mid])
        body = json.dumps({'message': {'content': json.dumps(data)}, 'done_reason': 'stop'}).encode()
        with patch('beliefs.urllib.request.urlopen', return_value=io.BytesIO(body)) as mocked:
            bid, result = self.beliefs.reflect('cuervo', engine, self.memory)
        payload = json.loads(mocked.call_args.args[0].data)
        self.assertFalse(payload['think'])
        self.assertFalse(payload['stream'])
        self.assertEqual(result['memory_ids'], [self.mid])
        self.assertEqual(self.beliefs.list(pending=True)[0]['id'], bid)

    def test_truncation(self):
        engine = SimpleNamespace(model='qwen3.5:4b', url='http://localhost:11434/api/chat')
        body = json.dumps({'message': {'content': '{}'}, 'done_reason': 'length'}).encode()
        with patch('beliefs.urllib.request.urlopen', return_value=io.BytesIO(body)):
            with self.assertRaises(ValueError):
                self.beliefs.reflect('identidad', engine, self.memory)
        self.assertEqual(self.beliefs.list(history=True), [])


if __name__ == '__main__':
    unittest.main()
