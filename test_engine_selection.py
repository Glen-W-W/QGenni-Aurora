"""Pruebas locales sin descargar modelos ni contactar Ollama."""
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout
from engine import LanguageModel
from memory import Memory
from beliefs import Beliefs
from preferences import Preferences
from states import InternalStates
from cognition import CognitiveController
from metacognition import Metacognition
import main

DEFAULT = 'qwen2.5:7b-instruct-q4_K_M'

class EngineSelectionTests(unittest.TestCase):
    def test_default_and_rollback(self):
        for env, expected in [('', DEFAULT), ('gemma4:e4b-it-q4_K_M','gemma4:e4b-it-q4_K_M'), ('qwen2.5:7b-instruct-q4_K_M',DEFAULT), ('qwen3.5:4b','qwen3.5:4b'), ('qwen3.5:9b','qwen3.5:9b'), ('qwen3.5:9b-q4_K_M','qwen3.5:9b-q4_K_M')]:
            with patch.dict(os.environ, {'GENNI_MODEL':env}):
                self.assertEqual(LanguageModel().model, expected)

    def test_gui_default_and_9b_override(self):
        import queue
        from genni_gui import CoreProcess
        for env, expected in [('', DEFAULT), ('qwen3.5:9b-q4_K_M','qwen3.5:9b-q4_K_M')]:
            with patch.dict(os.environ, {'GENNI_MODEL':env}), patch('genni_gui.subprocess.Popen') as pop, patch('genni_gui.threading.Thread'):
                core = CoreProcess(queue.Queue())
                self.assertEqual(core.model, expected)
                self.assertEqual(pop.call_args.kwargs['env']['GENNI_MODEL'], expected)
                self.assertEqual(pop.call_args.kwargs['env']['GENNI_MANAGED_SESSION'], '1')

    def test_default_model_managed_lifecycle(self):
        from model_session import ModelSession
        with patch.dict(os.environ, {'GENNI_MODEL':'', 'GENNI_MANAGED_SESSION':'1'}), patch('model_session.api', side_effect=[{'version':'1'}, {'done':True}, {'done':True}]) as api:
            engine = LanguageModel()
            session = ModelSession(engine.model)
            session.start()
            session.close()
            self.assertEqual(engine.keep_alive, -1)
            self.assertEqual(api.call_args_list[1].args[1]['model'], DEFAULT)
            self.assertEqual(api.call_args_list[1].args[1]['keep_alive'], -1)
            self.assertEqual(api.call_args_list[2].args[1]['model'], DEFAULT)
            self.assertEqual(api.call_args_list[2].args[1]['keep_alive'], 0)

    def test_no_cloud_or_silent_fallback(self):
        with patch.dict(os.environ, {'GENNI_MODEL':'gemma4:cloud'}):
            with self.assertRaises(ValueError):
                LanguageModel()

    def test_streaming_preserves_budget_and_local_endpoint(self):
        body = b'{"message":{"content":"Hola."},"done":false}\n{"done":true,"done_reason":"stop"}\n'
        with patch.dict(os.environ, {'GENNI_MODEL':''}), patch('urllib.request.urlopen',return_value=io.BytesIO(body)) as call, redirect_stdout(io.StringIO()):
            self.assertEqual(LanguageModel().generate([{'role':'user','content':'Hola'}],num_predict=64),'Hola.')
        req = call.call_args.args[0]
        payload = json.loads(req.data)
        self.assertEqual(req.full_url,'http://localhost:11434/api/chat')
        self.assertEqual(payload['model'],DEFAULT)
        self.assertEqual(payload['options'],{'num_ctx':4096,'num_predict':64,'temperature':.7})
        self.assertFalse(payload['think'])

    def test_structured_calls_all_use_selected_engine(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'GENNI_MODEL':''}):
            memory = Memory(Path(tmp)/'memory.db')
            try:
                engine = LanguageModel()
                beliefs = Beliefs(memory.connection)
                prefs = Preferences(memory.connection)
                meta = Metacognition(memory,beliefs,prefs,InternalStates(memory.connection),CognitiveController(memory.connection))
                cases = [
                    (lambda:beliefs.reflect('identidad',engine,memory),{'decision':'proponer','position':'La memoria aporta continuidad.','reason':'Conserva datos.','uncertainty':'No basta por sí sola.','confidence':'media','memory_ids':[]}),
                    (lambda:prefs.explore('animal',['gato','perro'],engine,memory),{'decision':'preferir','choice':'gato','reason':'Interés por su conducta.','strength':'leve','memory_ids':[]}),
                    (lambda:meta.examine('identidad',engine),{'observation':'Hay registros operativos.','uncertainty':'No prueban conciencia.','next_test':'Consultar registros.','references':['S']})
                ]
                for invoke, result in cases:
                    response = io.BytesIO(json.dumps({'message':{'content':json.dumps(result)},'done':True,'done_reason':'stop'}).encode())
                    with patch('urllib.request.urlopen',return_value=response) as call:
                        row_id,_ = invoke()
                    self.assertIsNotNone(row_id)
                    payload = json.loads(call.call_args.args[0].data)
                    self.assertEqual(payload['model'],DEFAULT)
                    self.assertIsInstance(payload['format'],dict)
                    self.assertFalse(payload['think'])
                    self.assertFalse(payload['stream'])
                    self.assertEqual(payload['options']['num_ctx'],4096)
                self.assertEqual(meta.read(row_id)['model'],DEFAULT)
            finally:
                memory.close()

    def test_startup_identity_view_without_rewriting_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'GENNI_MODEL':''}):
            root = Path(tmp); data = root/'data'; data.mkdir()
            identity = data/'identity.json'
            identity.write_text(json.dumps({'name':'QGenni','nickname':'Genni','language_model':'Qwen3.5 4B'}),encoding='utf-8')
            profile = data/'personality.json'
            profile.write_bytes((Path(__file__).parent/'data'/'personality.json').read_bytes())
            old_identity,old_profile = identity.read_bytes(),profile.read_bytes()
            body = b'{"message":{"content":"Hola."},"done":false}\n{"done":true,"done_reason":"stop"}\n'
            out = io.StringIO()
            with patch.object(main,'__file__',str(root/'main.py')), patch.object(main,'Memory',side_effect=lambda:Memory(data/'memory.db')), patch('builtins.input',side_effect=['Hola','/exit']), patch('urllib.request.urlopen',return_value=io.BytesIO(body)) as call, redirect_stdout(out):
                main.main()
            self.assertIn('Motor lingüístico: '+DEFAULT,out.getvalue())
            self.assertIn(DEFAULT,json.loads(call.call_args.args[0].data)['messages'][0]['content'])
            self.assertNotIn('Qwen es tu motor',json.loads(call.call_args.args[0].data)['messages'][0]['content'])
            self.assertEqual(identity.read_bytes(),old_identity)
            self.assertEqual(profile.read_bytes(),old_profile)

if __name__=='__main__':
    unittest.main()
