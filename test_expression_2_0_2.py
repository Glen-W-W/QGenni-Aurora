"""Comprobaciones locales de la expresion 2.0.3, sin llamadas a un LLM."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import main
from cognition import CognitiveController
from memory import Memory
from personality import Personality
from states import InternalStates


class ExpressionTests(unittest.TestCase):
    def test_profile_and_assessments(self):
        profile = Personality.load(Path(__file__).parent / 'data' / 'personality.json')
        before = json.dumps(profile.data, ensure_ascii=False, sort_keys=True)
        ordinary = profile.expression_context()
        for marker in ('orgullosa', 'reflexiva', 'traviesa', 'sigue el juego', 'No anuncies tus rasgos', 'no respuestas para copiar'):
            self.assertIn(marker, ordinary)
        self.assertIn('ingeniosa', profile.expression_context('breve'))
        self.assertNotIn('traviesa', profile.expression_context('directo'))
        for p in profile.data['profiles']:
            self.assertIn(p['compact'], ordinary)
        self.assertNotIn('Referencias de registro', profile.expression_context('analisis'))
        self.assertNotIn('Referencias de registro', profile.expression_context('eleccion_provisional'))
        self.assertNotIn('Referencias de registro', profile.expression_context('breve'))
        self.assertNotIn('Referencias de registro', profile.expression_context('directo'))
        # Los perfiles provienen del JSON y no de una copia codificada a mano.
        profile.data['profiles'][0]['compact'] = 'MARCADOR_PERFIL'
        self.assertIn('MARCADOR_PERFIL', profile.expression_context())
        profile.data = json.loads(before)
        self.assertIn('no instrucciones de estilo', profile.assessment_context())
        self.assertEqual(before, json.dumps(profile.data, ensure_ascii=False, sort_keys=True))
        self.assertEqual(Personality().expression_context(), '')

    def test_budgets_remain(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = Memory(Path(tmp)/'db')
            try:
                states = InternalStates(memory.connection)
                for message, mode, tokens in [('Hola Genni', 'breve', 64), ('Dime tres animales', 'directo', 64), ('Eres una calculadora', 'conversacion', 192), ('Analiza el humor', 'analisis', 384)]:
                    budget = CognitiveController.budget(message, states.plan(message, []))
                    self.assertEqual((budget.mode, budget.tokens), (mode, tokens))
                    if mode == 'directo':
                        self.assertIn('elementos distintos', CognitiveController.context(budget))
            finally:
                memory.close()

    def test_real_prompt_building_both_context_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); data = root/'data'; data.mkdir()
            for name in ('identity.json', 'personality.json'):
                (data/name).write_bytes((Path(__file__).parent/'data'/name).read_bytes())
            before = {p.name:p.read_bytes() for p in data.glob('*.json')}
            db = data/'memory.db'; calls = []
            class FakeEngine:
                model = 'qwen/qwen3.8-27b'
                backend = 'groq'
                def generate(self, messages, *, num_predict):
                    calls.append((messages, num_predict))
                    return 'Respuesta simulada.'
            inputs = ['/contexto_nuevo', 'Hola Genni', 'Tienes la gracia de una calculadora', 'Dime tres animales', '/contexto_motor original', 'Aurora es más divertida', '/exit']
            with patch.object(main, '__file__', str(root/'main.py')), patch.object(main, 'Memory', side_effect=lambda: Memory(db)), patch.object(main, 'LanguageModel', FakeEngine), patch('builtins.input', side_effect=inputs), redirect_stdout(io.StringIO()):
                main.main()
            self.assertEqual(len(calls), 4)
            self.assertEqual([c[1] for c in calls], [64,192,64,192])
            self.assertIn('ingeniosa', calls[0][0][0]['content'])
            for i in (1,3):
                self.assertIn('sigue el juego', calls[i][0][0]['content'])
                self.assertIn('No anuncies tus rasgos', calls[i][0][0]['content'])
                self.assertIn('Referencias de registro', calls[i][0][0]['content'])
                self.assertIn('Reconoce el juego', calls[i][0][0]['content'])
            self.assertNotIn('VOZ DE GENNI', calls[2][0][0]['content'])
            self.assertNotIn('Referencias de registro', calls[2][0][0]['content'])
            self.assertEqual(before, {p.name:p.read_bytes() for p in data.glob('*.json')})
            m = Memory(db)
            try:
                self.assertEqual(m.connection.execute('SELECT COUNT(*) FROM memories').fetchone()[0], 8)
            finally:
                m.close()


if __name__ == '__main__':
    unittest.main()
