import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from memory import Memory
from preferences import Preferences, parse_options
from beliefs import Beliefs


def candidate(choice='cuervo', decision='preferir', ids=None):
    return {'decision': decision, 'choice': choice, 'reason': 'Me interesa comparar su conducta.',
            'strength': 'media' if decision == 'preferir' else 'ninguna', 'memory_ids': ids or []}


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'memory.db'
        self.memory = Memory(self.path)
        self.mid = self.memory.remember('semantica', 'Glen declaró: «Mi animal favorito es el zorro.»')
        self.beliefs = Beliefs(self.memory.connection)
        self.prefs = Preferences(self.memory.connection)
        self.options = ['cuervo', 'zorro', 'búho']

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()

    def test_persistence_and_operational_choice(self):
        pid = self.prefs.propose('animal', self.options, candidate(), [], [])
        self.assertIsNone(self.prefs.choose('animal', self.options))
        self.prefs.review(pid, True)
        self.memory.close()
        self.memory = Memory(self.path)
        self.prefs = Preferences(self.memory.connection)
        self.assertEqual(self.prefs.choose('ANIMAL', ['zorro','cuervo']), ('cuervo', pid))
        self.assertIsNone(self.prefs.choose('animal', ['cuervo','gato']))
        self.assertIsNone(self.prefs.choose('animal', ['búho','zorro']))
        self.assertEqual(self.prefs.relevant('¿Qué animal prefieres?')[0]['id'], pid)
        self.assertEqual(self.memory.search('zorro')[0]['id'], self.mid)
        self.assertEqual(self.prefs.current('animal')['choice'], 'cuervo')

    def test_revision_rejection_and_indifference(self):
        p1 = self.prefs.propose('animal', self.options, candidate(), [], [])
        self.prefs.review(p1, True)
        p2 = self.prefs.propose('animal', self.options, candidate('zorro'), [], [])
        self.prefs.review(p2, False)
        self.assertEqual(self.prefs.current('animal')['id'], p1)
        p3 = self.prefs.propose('animal', self.options, candidate('', 'indiferente'), [], [])
        self.prefs.review(p3, True)
        self.assertIsNone(self.prefs.choose('animal', self.options))
        history = {r['id']: r for r in self.prefs.list(history=True)}
        self.assertEqual(history[p1]['superseded_by'], p3)
        self.assertEqual(history[p2]['status'], 'rejected')
        self.assertEqual(history[p3]['decision'], 'indiferente')

    def test_abstention_and_validation(self):
        self.assertIsNone(self.prefs.propose('animal', self.options, candidate('', 'abstenerse'), [], []))
        self.assertEqual(self.prefs.list(history=True), [])
        for bad in (candidate('perro'), candidate(ids=[999]), candidate('cuervo', 'indiferente')):
            with self.assertRaises(ValueError):
                self.prefs.propose('animal', self.options, bad, [], [])
        with self.assertRaises(ValueError):
            parse_options('animal | buho | búho')
        self.assertEqual(parse_options('animal | cuervo | zorro'), ('animal', ['cuervo', 'zorro']))

    def test_pending_duplicate(self):
        self.prefs.propose('animal', self.options, candidate(), [], [])
        with self.assertRaises(ValueError):
            self.prefs.propose('ANIMAL', self.options, candidate('zorro'), [], [])
        self.assertEqual(len(self.prefs.list(pending=True)), 1)

    def test_mocked_ollama(self):
        engine = SimpleNamespace(model='qwen3.5:4b', url='http://localhost:11434/api/chat')
        body = json.dumps({'message': {'content': json.dumps(candidate(ids=[self.mid]))}, 'done_reason': 'stop'}).encode()
        with patch('preferences.urllib.request.urlopen', return_value=io.BytesIO(body)) as mocked:
            pid, data = self.prefs.explore('animal', self.options, engine, self.memory)
        payload = json.loads(mocked.call_args.args[0].data)
        self.assertFalse(payload['think'])
        self.assertFalse(payload['stream'])
        self.assertEqual(data['memory_ids'], [self.mid])
        self.assertEqual(self.prefs.list(pending=True)[0]['id'], pid)

    def test_truncation(self):
        engine = SimpleNamespace(model='qwen3.5:4b', url='http://localhost:11434/api/chat')
        body = json.dumps({'message': {'content': '{}'}, 'done_reason': 'length'}).encode()
        with patch('preferences.urllib.request.urlopen', return_value=io.BytesIO(body)):
            with self.assertRaises(ValueError):
                self.prefs.explore('animal', self.options, engine, self.memory)
        self.assertEqual(self.prefs.list(history=True), [])

if __name__ == '__main__':
    unittest.main()
