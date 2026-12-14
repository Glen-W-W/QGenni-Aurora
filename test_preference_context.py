import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from memory import Memory
from personality import Personality
from preferences import Preferences
from cognition import CognitiveController
from states import InternalStates


class PreferenceContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.memory = Memory(Path(self.tmp.name) / 'memory.db')
        self.personality = Personality.load(Path(__file__).parent / 'data' / 'personality.json')
        self.preferences = Preferences(self.memory.connection, self.personality)
        self.engine = SimpleNamespace(model='qwen3.5:4b', url='http://localhost:11434/api/chat')

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()

    def explore(self, decision, choice='', reason='Falta información concreta para comparar.'):
        result = {'decision':decision, 'choice':choice, 'reason':reason,
                  'strength':'leve' if choice else 'ninguna', 'memory_ids':[]}
        body = json.dumps({'message':{'content':json.dumps(result)}, 'done_reason':'stop'}).encode()
        with patch('preferences.urllib.request.urlopen', return_value=io.BytesIO(body)) as call:
            pid, data = self.preferences.explore('animal', ['perro','gato','vaca'], self.engine, self.memory)
            payload = json.loads(call.call_args.args[0].data)
            self.assertEqual(call.call_count, 1)
        return pid, data, payload

    def test_isolated_comparison_and_approval(self):
        self.memory.remember('semantica','Glen declaró que su animal favorito es el gato.')
        self.memory.save_turn('Mi favorito es el gato.', 'No tengo gustos propios.')
        pid, data, payload = self.explore('preferir','vaca','Me interesa su conducta social.')
        sent = json.loads(payload['messages'][1]['content'])
        self.assertEqual(sent['memories'], [])
        self.assertEqual(sent['recent'], [])
        self.assertNotIn('No tengo gustos propios.', str(payload))
        self.assertIn('No tener un favorito previo no impide evaluar', payload['messages'][0]['content'])
        self.assertEqual(self.preferences.list(), [])
        self.preferences.review(pid, True)
        self.assertEqual(self.preferences.choose('animal',['perro','gato','vaca']), ('vaca',pid))
        self.assertEqual(len(self.memory.search('gato')),1)
        _, _, payload = self.explore('abstenerse')
        self.assertEqual(json.loads(payload['messages'][1]['content'])['previous']['choice'],'vaca')

    def test_abstention_is_not_forced_into_preference(self):
        pid, data, _ = self.explore('abstenerse')
        self.assertIsNone(pid)
        self.assertEqual(self.preferences.list(history=True), [])

    def test_indifference_is_distinct_from_abstention(self):
        pid, _, _ = self.explore('indiferente', reason='Empate según el criterio de exploración.')
        self.preferences.review(pid, True)
        self.assertEqual(self.preferences.current('animal')['decision'],'indiferente')
        self.assertIsNone(self.preferences.choose('animal',['perro','gato','vaca']))

    def test_direct_list_requests_distinct_items(self):
        states = InternalStates(self.memory.connection)
        text = 'Dime tres animales'
        budget = CognitiveController.budget(text, states.plan(text, []))
        self.assertIn('elementos distintos', CognitiveController.context(budget))
        self.assertTrue(self.personality.expression_context('directo'))

if __name__ == '__main__':
    unittest.main()
