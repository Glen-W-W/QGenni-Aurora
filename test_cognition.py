import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from cognition import CognitiveController
from engine import LanguageModel
from memory import Memory
from states import InternalStates
from preferences import Preferences
import main


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'memory.db'
        self.memory = Memory(self.path)
        self.states = InternalStates(self.memory.connection)
        self.controller = CognitiveController(self.memory.connection)

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()

    def test_routes(self):
        c = self.controller
        self.assertEqual(c.route('Genni, reflexiona sobre identidad personal.').argument, 'identidad personal')
        self.assertEqual(c.route('Elige un animal entre cuervo, zorro y búho.').argument, 'animal | cuervo | zorro | búho')
        self.assertEqual(c.route('Explora un animal entre cuervo y zorro.').mode, 'explorar')
        for text in ('No reflexiones sobre esto', '¿Qué opinas de los zorros?', 'Elige un animal entre cuervo y cuervo'):
            self.assertEqual(c.route(text).mode, 'chat')

    def test_budgets_and_preview(self):
        for text, expected in [('Hola Genni',64),('Qué es existir?',192),('Analiza la identidad',384)]:
            self.assertEqual(self.controller.budget(text,self.states.plan(text,[])).tokens,expected)
        self.assertEqual(self.states.history(), [])
        self.assertEqual(self.controller.history(), [])
        for i in range(10):
            plan = self.states.plan('Astronomía',[])
            mid = self.memory.save_turn('Astronomía','Respuesta')
            self.states.commit(plan,mid)
        self.assertEqual(self.controller.budget('Astronomía',self.states.plan('Astronomía',[])).tokens,128)

    def test_controller_persistence(self):
        budget = self.controller.budget('Hola',self.states.plan('Hola',[]))
        mid = self.memory.save_turn('Hola','Hola')
        self.controller.record(mid,budget,0,0,0,0)
        self.controller.record(mid,budget,0,0,0,0)
        with_other = Memory(self.path)
        try:
            rows = CognitiveController(with_other.connection).history()
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['token_budget'],64)
        finally:
            with_other.close()

    def test_engine_stream_and_budget(self):
        chunks = [json.dumps({'message':{'content':'Hola'},'done':False}).encode(),json.dumps({'done':True,'done_reason':'stop'}).encode()]
        with patch('urllib.request.urlopen', return_value=io.BytesIO(b'\n'.join(chunks))) as call, redirect_stdout(io.StringIO()):
            self.assertEqual(LanguageModel().generate([],num_predict=64),'Hola')
        payload = json.loads(call.call_args.args[0].data)
        self.assertEqual(payload['options']['num_predict'],64)
        self.assertFalse(payload['think'])

    def test_engine_incomplete_stream(self):
        with patch('urllib.request.urlopen',return_value=io.BytesIO(b'{"message":{"content":"hola"},"done":false}\n')),redirect_stdout(io.StringIO()):
            with self.assertRaises(ValueError):
                LanguageModel().generate([])

    def test_integration_routes_and_state_command(self):
        root = Path(self.tmp.name)
        (root/'data').mkdir()
        (root/'data'/'identity.json').write_text(json.dumps({'name':'QGenni','nickname':'Genni'}),encoding='utf-8')
        mid = self.memory.remember('semantica','Ejemplo de prueba')
        prefs = Preferences(self.memory.connection)
        pid = prefs.propose('animal',['cuervo','zorro'],{'decision':'preferir','choice':'cuervo','reason':'Prueba simulada','strength':'leve','memory_ids':[]},[],[])
        prefs.review(pid,True)
        calls = []
        class FakeEngine:
            def generate(self,messages,*,num_predict):
                calls.append(num_predict)
                return 'Respuesta simulada.'
        def fake_reflect(self,topic,engine,memory):
            return None, {'reason':'Reflexión simulada sobre '+topic}
        inputs = [f'/estado {mid} cuestionado','/estado_interno','/plan Hola','Hola','Analiza la identidad','Elige un animal entre cuervo y zorro','Reflexiona sobre identidad personal','/historial_control','/exit']
        out = io.StringIO()
        with patch.object(main,'__file__',str(root/'main.py')),patch.object(main,'Memory',side_effect=lambda: Memory(self.path)),patch.object(main,'LanguageModel',FakeEngine),patch.object(main.Beliefs,'reflect',fake_reflect),patch('builtins.input',side_effect=inputs),redirect_stdout(out):
            main.main()
        self.assertEqual(calls,[64,384])
        self.assertIn('Elección operativa de Genni: cuervo',out.getvalue())
        self.assertIn('Reflexión simulada sobre identidad personal',out.getvalue())
        self.assertIn('Estado operativo actual',out.getvalue())
        self.assertEqual(len(self.controller.history()),2)
        self.assertEqual(len(self.states.history()),2)


if __name__ == '__main__':
    unittest.main()
