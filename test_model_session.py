import io
import json
import os
import unittest
from unittest.mock import Mock, patch
from contextlib import redirect_stdout
from engine import LanguageModel
from model_session import ModelSession
import genni_gui_bridge

MODEL = 'qwen3.5:9b-q4_K_M'

class SessionTests(unittest.TestCase):
    def test_existing_server_preload_unload(self):
        with patch('model_session.api', side_effect=[{'version':'1'}, {'done':True}, {'done':True}]) as api, patch('model_session.subprocess.Popen') as pop:
            session = ModelSession(MODEL)
            session.start()
            session.close()
            session.close()
            self.assertEqual(api.call_count, 3)
            self.assertEqual(api.call_args_list[1].args[1]['keep_alive'], -1)
            self.assertEqual(api.call_args_list[1].args[1]['options'], {'num_ctx':4096})
            self.assertEqual(api.call_args_list[2].args[1]['keep_alive'], 0)
            self.assertEqual(api.call_args_list[2].args[1]['model'], MODEL)
            pop.assert_not_called()

    def test_owned_server_closed_after_unload(self):
        process = Mock()
        process.poll.return_value = None
        with patch.object(ModelSession, 'reachable', side_effect=[False,True]), patch('model_session.ollama_path', return_value='ollama'), patch('model_session.subprocess.Popen', return_value=process) as pop, patch('model_session.api', return_value={'done':True}) as api:
            session = ModelSession(MODEL)
            session.start(); session.close()
            self.assertEqual(pop.call_args.args[0], ['ollama','serve'])
            self.assertEqual(pop.call_args.kwargs['env']['OLLAMA_HOST'], '127.0.0.1:11434')
            self.assertEqual(api.call_args.args[1]['keep_alive'], 0)
            process.terminate.assert_called_once()
            process.wait.assert_called_once()

    def test_owned_server_closed_even_if_unload_fails(self):
        process=Mock(); process.poll.return_value=None
        session=ModelSession(MODEL); session.owned_server=process; session.preload_attempted=True
        with patch('model_session.api', side_effect=RuntimeError('error')):
            with self.assertRaises(RuntimeError): session.close()
        process.terminate.assert_called_once()

    def test_bridge_order_and_exit(self):
        wire=io.StringIO(); incoming=io.StringIO('')
        session=Mock(); actions=[]
        session.start.side_effect=lambda:actions.append('load')
        session.close.side_effect=lambda:actions.append('unload')
        with patch.dict(os.environ, {'GENNI_MODEL':MODEL,'GENNI_MANAGED_SESSION':'1'}), patch('sys.stdout',wire), patch('sys.stdin',incoming), patch('model_session.ModelSession',return_value=session), patch('main.main',side_effect=lambda:(actions.append('main'), input())):
            self.assertEqual(genni_gui_bridge.run(),0)
        self.assertEqual(actions,['load','main','unload'])
        self.assertEqual([json.loads(l)['kind'] for l in wire.getvalue().splitlines()], ['warming','ready','unloading','stopped'])

    def test_bridge_failed_start_cleans_up(self):
        session=Mock(); session.start.side_effect=RuntimeError('bad load')
        wire=io.StringIO()
        with patch.dict(os.environ, {'GENNI_MODEL':MODEL,'GENNI_MANAGED_SESSION':'1'}), patch('sys.stdout',wire), patch('model_session.ModelSession',return_value=session), patch('main.main') as main:
            self.assertEqual(genni_gui_bridge.run(),1)
        main.assert_not_called(); session.close.assert_called_once()

    def test_keep_alive_in_chat_and_cli_unchanged(self):
        for managed, expected in [('1',-1),('0','10m')]:
            with patch.dict(os.environ, {'GENNI_MODEL':MODEL,'GENNI_MANAGED_SESSION':managed}), patch('engine.urllib.request.urlopen',return_value=io.BytesIO(b'{"done":true}\n')) as call, redirect_stdout(io.StringIO()):
                LanguageModel().generate([])
            self.assertEqual(json.loads(call.call_args.args[0].data)['keep_alive'],expected)

    def test_all_structured_calls_keep_model_loaded(self):
        from memory import Memory
        from beliefs import Beliefs
        from preferences import Preferences
        from metacognition import Metacognition
        from states import InternalStates
        from cognition import CognitiveController
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{'GENNI_MODEL':MODEL,'GENNI_MANAGED_SESSION':'1'}):
            m=Memory(Path(tmp)/'test.db')
            try:
                b=Beliefs(m.connection); p=Preferences(m.connection)
                meta=Metacognition(m,b,p,InternalStates(m.connection),CognitiveController(m.connection)); engine=LanguageModel()
                cases=[(lambda:b.reflect('identidad',engine,m),{'decision':'proponer','position':'La memoria aporta continuidad.','reason':'Conserva datos.','uncertainty':'No basta.','confidence':'media','memory_ids':[]}), (lambda:p.explore('animal',['gato','perro'],engine,m),{'decision':'preferir','choice':'gato','reason':'Interés por su conducta.','strength':'leve','memory_ids':[]}), (lambda:meta.examine('identidad',engine),{'observation':'Hay registros operativos.','uncertainty':'No prueban conciencia.','next_test':'Consultar registros.','references':['S']})]
                for invoke, result in cases:
                    body=json.dumps({'message':{'content':json.dumps(result)},'done':True,'done_reason':'stop'}).encode()
                    with patch('urllib.request.urlopen',return_value=io.BytesIO(body)) as call:
                        rid,_=invoke()
                    self.assertIsNotNone(rid)
                    self.assertEqual(json.loads(call.call_args.args[0].data)['keep_alive'],-1)
            finally: m.close()

if __name__=='__main__': unittest.main()
