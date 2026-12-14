import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import main
from cognition import CognitiveController
from memory import Memory
from personality import Personality
from preferences import Preferences
from states import InternalStates


class ChoiceIsolationTests(unittest.TestCase):
    def test_default_criterion_is_supplied_without_user_preferences(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = Memory(Path(tmp) / 'memory.db')
            try:
                memory.remember('semantica', 'Mi animal favorito es el zorro.')
                profile = Personality.load(Path(__file__).parent / 'data' / 'personality.json')
                prefs = Preferences(memory.connection, profile)
                candidate = dict(decision='preferir', choice='vaca', reason='Me interesa su conducta social.', strength='leve', memory_ids=[])
                body = json.dumps({'message': {'content': json.dumps(candidate)}}).encode()
                engine = SimpleNamespace(model='test', url='http://localhost:11434/api/chat')
                with patch('preferences.urllib.request.urlopen', return_value=io.BytesIO(body)) as call:
                    pid, _ = prefs.explore('animal', ['perro', 'gato', 'vaca'], engine, memory)
                payload = json.loads(call.call_args.args[0].data)
                self.assertIn('Ya tienes el criterio', payload['messages'][0]['content'])
                self.assertNotIn('zorro', str(payload))
                self.assertIsNone(prefs.current('animal'))
                prefs.review(pid, True)
                self.assertEqual(prefs.choose('animal', ['perro', 'gato', 'vaca']), ('vaca', pid))
            finally:
                memory.close()

    def test_conversation_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'data').mkdir()
            (root / 'data' / 'identity.json').write_text(json.dumps({'name':'QGenni','nickname':'Genni'}), encoding='utf-8')
            (root / 'data' / 'personality.json').write_bytes((Path(__file__).parent / 'data' / 'personality.json').read_bytes())
            path = root / 'memory.db'
            memory = Memory(path)
            memory.remember('semantica', 'Glen declaró que su animal favorito es el zorro.')
            memory.save_turn('Mi animal favorito es el zorro.', 'El zorro es tu favorito.')
            memory.close()
            calls = []
            class FakeEngine:
                def generate(self, messages, *, num_predict):
                    calls.append(messages)
                    return 'León, elefante y ardilla.' if len(calls) == 2 else 'El gato.'
            inputs = ['Genni, dime que animal prefieres entre un perro, gato y vaca?', 'Genni, dime tres animales diferentes.', '¿Cuál elegirías para conocer mejor?', '/exit']
            with patch.object(main, '__file__', str(root / 'main.py')), patch.object(main, 'Memory', side_effect=lambda: Memory(path)), patch.object(main, 'LanguageModel', FakeEngine), patch('builtins.input', side_effect=inputs), redirect_stdout(io.StringIO()):
                main.main()
            self.assertEqual(len(calls), 3)
            self.assertEqual(len(calls[0]), 2)
            self.assertNotIn('zorro', str(calls[0]))
            self.assertNotIn('ESTADO OPERATIVO SIMULADO', calls[0][0]['content'])
            self.assertEqual(len(calls[2]), 4)
            self.assertEqual(calls[2][-2]['content'], 'León, elefante y ardilla.')
            self.assertNotIn('zorro', str(calls[2]))
            self.assertNotIn('El gato.', str(calls[2]))
            self.assertIn('No introduzcas opciones ajenas', calls[2][0]['content'])
            memory = Memory(path)
            try:
                self.assertEqual(len(memory.search('zorro')), 1)
                self.assertEqual(Preferences(memory.connection).list(), [])
            finally:
                memory.close()

if __name__ == '__main__':
    unittest.main()
