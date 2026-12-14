"""Pruebas sin red, credenciales reales ni base de datos del usuario."""
import io
import json
import os
from pathlib import Path
import queue
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from urllib.error import HTTPError

import groq_backend as groq
from engine import LanguageModel, DEFAULT_MODEL
from memory import Memory
from beliefs import Beliefs
from preferences import Preferences
from metacognition import Metacognition
from states import InternalStates
from cognition import CognitiveController
import genni_gui_bridge
from genni_gui import CoreProcess
from performance import show

ENV = {'GENNI_BACKEND': 'groq', 'GROQ_API_KEY': 'gsk_fakeTestKey123', 'GENNI_MODEL': DEFAULT_MODEL}


def response(content, reason='stop'):
    return io.BytesIO(json.dumps({'choices': [{'message': {'content': content}, 'finish_reason': reason}],
        'usage': {'prompt_tokens': 20, 'completion_tokens': 40, 'prompt_time': .01,
                  'completion_time': .1, 'queue_time': .2, 'total_time': .11,
                  'prompt_tokens_details': {'cached_tokens': 5}}}, ensure_ascii=False).encode('utf-8'))


class GroqTests(unittest.TestCase):
    def test_default_is_local_even_with_key(self):
        with patch.dict(os.environ, {**ENV, 'GENNI_BACKEND': ''}):
            self.assertEqual(LanguageModel().backend, 'local')

    def test_missing_key_fails_closed(self):
        with patch.dict(os.environ, {**ENV, 'GROQ_API_KEY': ''}), patch('groq_backend._open') as remote:
            with self.assertRaises(ValueError):
                LanguageModel()
            remote.assert_not_called()

    def test_utf8_chat_budget_and_metrics(self):
        messages = [{'role': 'system', 'content': 'Eres Genni.'}, {'role': 'user', 'content': '¿Qué tal?'}]
        with patch.dict(os.environ, ENV), patch('groq_backend._open', return_value=response('¡Bien, cariño!')) as remote, redirect_stdout(io.StringIO()):
            model = LanguageModel()
            self.assertEqual(model.generate(messages, num_predict=96), '¡Bien, cariño!')
        req = remote.call_args.args[0]
        self.assertEqual(req.full_url, groq.URL)
        self.assertEqual(req.get_header('Authorization'), 'Bearer '+ENV['GROQ_API_KEY'])
        data = json.loads(req.data)
        self.assertEqual(data['model'], groq.MODEL)
        self.assertEqual(data['messages'], messages)
        self.assertEqual(data['max_completion_tokens'], 96)
        self.assertEqual(data['reasoning_effort'], 'none')
        self.assertNotIn('keep_alive', data)
        metric = model.performance_history[-1]
        self.assertEqual(metric['tokens_s'], 400)
        self.assertEqual(metric['cola_s'], .2)
        self.assertIsNone(metric['primer_fragmento_s'])
        self.assertIn('Groq:', show(model.performance_history))

    def test_quota_never_retries_or_falls_back(self):
        error = HTTPError(groq.URL, 429, 'limit', {}, io.BytesIO(b'{}'))
        with patch.dict(os.environ, ENV), patch('groq_backend._open', side_effect=error) as remote, patch('urllib.request.urlopen') as local:
            engine = LanguageModel()
            with self.assertRaisesRegex(ValueError, '429'):
                engine.generate([{'role':'user','content':'Hola'}])
            remote.assert_called_once()
            local.assert_not_called()
            self.assertEqual(len(engine.performance_history), 0)

    def test_structured_calls_keep_local_validation(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, ENV):
            m = Memory(Path(tmp)/'memory.db')
            try:
                engine = LanguageModel(); b = Beliefs(m.connection); p = Preferences(m.connection)
                meta = Metacognition(m,b,p,InternalStates(m.connection),CognitiveController(m.connection))
                cases = [(lambda:b.reflect('identidad',engine,m), {'decision':'proponer','position':'La memoria aporta continuidad.','reason':'Conserva datos.','uncertainty':'No basta.','confidence':'media','memory_ids':[]}),
                         (lambda:p.explore('animal',['gato','perro'],engine,m), {'decision':'preferir','choice':'gato','reason':'Interés por su conducta.','strength':'leve','memory_ids':[]}),
                         (lambda:meta.examine('identidad',engine), {'observation':'Hay registros operativos.','uncertainty':'No prueban conciencia.','next_test':'Consultar registros.','references':['S']})]
                for invoke, data in cases:
                    with patch('groq_backend._open', return_value=response(json.dumps(data,ensure_ascii=False))) as remote:
                        rid, _ = invoke()
                    self.assertIsNotNone(rid)
                    payload = json.loads(remote.call_args.args[0].data)
                    self.assertEqual(payload['response_format']['type'], 'json_schema')
                    self.assertTrue(payload['response_format']['json_schema']['strict'])
                    self.assertEqual(payload['reasoning_format'], 'hidden')
                with patch('groq_backend._open', return_value=response('{}','length')):
                    with self.assertRaises(ValueError): b.reflect('otro tema',engine,m)
                self.assertEqual(m.connection.execute('SELECT COUNT(*) FROM beliefs').fetchone()[0],1)
                self.assertEqual(meta.read(rid)['model'],groq.MODEL)
            finally: m.close()

    def test_remote_gui_does_not_launch_ollama(self):
        wire = io.StringIO()
        with patch.dict(os.environ,{**ENV,'GENNI_MANAGED_SESSION':'1'}), patch('sys.stdout',wire), patch('sys.stdin',io.StringIO('')), patch('model_session.ModelSession') as local, patch('main.main',side_effect=lambda:input()):
            self.assertEqual(genni_gui_bridge.run(),0)
        local.assert_not_called()
        self.assertEqual([json.loads(l)['kind'] for l in wire.getvalue().splitlines()],['ready','stopped'])

    def test_gui_child_provider_is_explicit(self):
        for provider, model in [('groq',groq.MODEL),('local',DEFAULT_MODEL)]:
            with patch.dict(os.environ,{**ENV,'GENNI_BACKEND':provider}), patch('genni_gui.subprocess.Popen') as pop, patch('genni_gui.threading.Thread'):
                core = CoreProcess(queue.Queue())
                self.assertEqual(core.model,model)
                self.assertEqual(pop.call_args.kwargs['env']['GENNI_BACKEND'],provider)
                self.assertEqual('GROQ_API_KEY' in pop.call_args.kwargs['env'],provider=='groq')

    def test_malformed_remote_response_is_not_saved(self):
        with patch.dict(os.environ,ENV),patch('groq_backend._open',return_value=io.BytesIO(b'{"choices":[]}')):
            engine = LanguageModel()
            with self.assertRaises(ValueError): engine.generate([])
            self.assertFalse(engine.performance_history)

if __name__ == '__main__': unittest.main()
