import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import redirect_stdout
from memory import Memory
from states import InternalStates


class IntegrationTest(unittest.TestCase):
    def test_main_turns_and_diagnostics(self):
        calls = []
        class FakeEngine:
            def generate(self, messages, **kwargs):
                calls.append(messages)
                return 'Respuesta simulada.'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'data').mkdir()
            (root/'data'/'identity.json').write_text(json.dumps({'name':'QGenni','nickname':'Genni'}), encoding='utf-8')
            spec = importlib.util.spec_from_file_location('genni_test_main', Path(__file__).with_name('main.py'))
            module = importlib.util.module_from_spec(spec)
            with patch.dict(sys.modules, {'engine': SimpleNamespace(LanguageModel=FakeEngine)}):
                spec.loader.exec_module(module)
            module.__file__ = str(root/'main.py')
            inputs = [' /estado_interno', *(['Astronomía y planetas'] * 10), '/historial_estados 2', '/exit']
            output = io.StringIO()
            with patch.object(module, 'Memory', side_effect=lambda: Memory(root/'data'/'memory.db')), patch('builtins.input', side_effect=inputs), redirect_stdout(output):
                module.main()
            self.assertEqual(len(calls), 10)
            self.assertIn('ESTADO OPERATIVO SIMULADO', calls[-1][0]['content'])
            self.assertEqual(len(calls[-1]), 6)  # system, cuatro mensajes, usuario
            self.assertIn('Estado operativo actual', output.getvalue())
            self.assertIn('contexto: 4 mensajes, 2 recuerdos', output.getvalue())
            memory = Memory(root/'data'/'memory.db')
            try:
                self.assertEqual(len(InternalStates(memory.connection).history(20)), 10)
            finally:
                memory.close()


if __name__ == '__main__':
    unittest.main()
