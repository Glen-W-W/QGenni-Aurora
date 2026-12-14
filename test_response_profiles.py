import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

import main
import genni_gui_bridge
from cognition import CognitiveController
from response_profiles import set_profile, current_profile
from memory import Memory


class ProfileTests(unittest.TestCase):
    def tearDown(self):
        set_profile('auto')

    def test_budgets_preserve_context_and_short_routes(self):
        state = SimpleNamespace(recent_limit=6, memory_limit=3, values={'saturacion': .2})
        for message, expected in [('Hola Genni', (64,64,64)), ('Dime tres animales', (64,64,64)),
                                  ('Cuál prefieres', (96,96,96)), ('Qué opinas del mar', (96,192,384)),
                                  ('Analiza la identidad', (96,384,512))]:
            budgets=[]
            for profile in ('fast','auto','detail'):
                set_profile(profile)
                budgets.append(CognitiveController.budget(message,state))
            self.assertEqual(tuple(b.tokens for b in budgets), expected)
            self.assertEqual(len({(b.mode,b.recent,b.memories,b.beliefs,b.preferences) for b in budgets}),1)
        state.values['saturacion']=.9
        for profile,expected in [('fast',96),('auto',128),('detail',256)]:
            set_profile(profile)
            self.assertEqual(CognitiveController.budget('El mar',state).tokens,expected)

    def test_validation(self):
        set_profile('fast')
        for val in (None, [], 'otro'):
            with self.assertRaises(ValueError): set_profile(val)
        self.assertEqual(current_profile(),'fast')

    def test_bridge_main_ollama_and_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); data=root/'data'; data.mkdir()
            (data/'identity.json').write_text(json.dumps({'name':'QGenni','nickname':'Genni'}),encoding='utf-8')
            profile=data/'personality.json'
            profile.write_bytes((Path(main.__file__).parent/'data'/'personality.json').read_bytes())
            before=profile.read_bytes()
            requests=[]
            def ollama(req,timeout):
                requests.append(json.loads(req.data))
                return io.BytesIO(b'{"message":{"content":"Respuesta."},"done":false}\n{"done":true,"done_reason":"stop"}\n')
            turns=[{'text':'/plan Analiza el mar','profile':'fast'}, {'text':'Analiza el mar','profile':'fast'},
                   {'text':'Analiza el mar','profile':'auto'}, {'text':'Analiza el mar','profile':'detail'},
                   {'text':'Analiza el mar'}, {'text':'/exit'}]
            wire=io.StringIO(); incoming=io.StringIO(''.join(json.dumps(t)+'\n' for t in turns))
            with patch.object(main,'__file__',str(root/'main.py')), patch.object(main,'Memory',side_effect=lambda:Memory(data/'memory.db')), patch('sys.stdin',incoming), patch('sys.stdout',wire), patch('urllib.request.urlopen',side_effect=ollama):
                self.assertEqual(genni_gui_bridge.run(),0)
            self.assertEqual([r['options']['num_predict'] for r in requests],[96,384,512,384])
            self.assertTrue(all(r['think'] is False and r['options']['num_ctx']==4096 for r in requests))
            events=[json.loads(line) for line in wire.getvalue().splitlines()]
            self.assertIn('máximo 96 tokens',''.join(e.get('text','') for e in events))
            memory=Memory(data/'memory.db')
            try:
                history=CognitiveController(memory.connection).history()
                self.assertEqual([r['token_budget'] for r in history],[384,512,384,96])
            finally: memory.close()
            self.assertEqual(before,profile.read_bytes())

    def test_structured_calls_keep_original_budgets(self):
        # Los esquemas JSON no se recortan con el selector de chat.
        from beliefs import Beliefs
        from preferences import Preferences
        from metacognition import Metacognition
        from states import InternalStates
        from engine import LanguageModel
        with tempfile.TemporaryDirectory() as tmp:
            m=Memory(Path(tmp)/'memory.db')
            try:
                b=Beliefs(m.connection); p=Preferences(m.connection)
                meta=Metacognition(m,b,p,InternalStates(m.connection),CognitiveController(m.connection))
                engine=LanguageModel()
                cases=[(lambda:b.reflect('identidad',engine,m),360,{'decision':'proponer','position':'La memoria aporta continuidad.','reason':'Conserva datos.','uncertainty':'No basta por sí sola.','confidence':'media','memory_ids':[]}),
                       (lambda:p.explore('animal',['gato','perro'],engine,m),300,{'decision':'preferir','choice':'gato','reason':'Interés por su conducta.','strength':'leve','memory_ids':[]}),
                       (lambda:meta.examine('identidad',engine),360,{'observation':'Hay registros operativos.','uncertainty':'No prueban conciencia.','next_test':'Consultar registros.','references':['S']})]
                set_profile('fast')
                for call,limit,result in cases:
                    response=io.BytesIO(json.dumps({'message':{'content':json.dumps(result)},'done':True,'done_reason':'stop'}).encode())
                    with patch('urllib.request.urlopen',return_value=response) as mocked:
                        rid,_=call()
                    self.assertIsNotNone(rid)
                    self.assertEqual(json.loads(mocked.call_args.args[0].data)['options']['num_predict'],limit)
            finally: m.close()

if __name__=='__main__': unittest.main()
