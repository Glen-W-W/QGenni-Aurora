import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import main
from personality import Personality
from memory import Memory
from beliefs import Beliefs
from preferences import Preferences
from states import InternalStates
from cognition import CognitiveController
from metacognition import Metacognition

PROFILE = Path(__file__).parent / 'data' / 'personality.json'


class PersonalityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.profile = Personality.load(PROFILE)
        self.memory = Memory(self.root / 'memory.db')
        self.engine = SimpleNamespace(model='qwen3.5:4b',url='http://localhost:11434/api/chat')

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()

    def response(self, payload):
        return io.BytesIO(json.dumps({'message':{'content':json.dumps(payload)},'done':True,'done_reason':'stop'}).encode())

    def test_profiles_and_identity_unchanged(self):
        original = {'name':'QGenni','personality':{'traits':['original']},'conversation_examples':[1]}
        self.assertEqual(self.profile.identity_view(original), {'name':'QGenni'})
        self.assertIn('personality', original)
        for i in range(1,4):
            p = self.profile.inspect(str(i))
            self.assertTrue(p['sections'])
            self.assertIn(p['compact'],self.profile.context())
        self.assertLess(len(self.profile.context()), 2201)
        for name in ['jinni','sunbringer','remielle','zenless']:
            self.assertNotIn(name, json.dumps(self.profile.data).lower())

    def test_fallback_and_invalid(self):
        path = self.root/'personality.json'
        old = {'name':'QGenni','personality':{'traits':['original']}}
        self.assertEqual(Personality.load(path).identity_view(old),old)
        path.write_text('{"enabled":false}',encoding='utf-8')
        self.assertFalse(Personality.load(path).active)
        path.write_text('{"enabled":true}',encoding='utf-8')
        with self.assertRaises(ValueError):
            Personality.load(path)

    def test_chat_profile_and_readonly_diagnostics(self):
        data_dir = self.root/'data'; data_dir.mkdir()
        identity = data_dir/'identity.json'
        identity.write_text(json.dumps({'name':'QGenni','nickname':'Genni','personality':{'traits':['old_marker']}}),encoding='utf-8')
        shutil.copyfile(PROFILE,data_dir/'personality.json')
        before = identity.read_bytes(); profile_before = (data_dir/'personality.json').read_bytes()
        calls=[]
        class FakeEngine:
            def generate(self,messages,*,num_predict):
                calls.append(messages); return 'Hola.'
        out=io.StringIO()
        with patch.object(main,'__file__',str(self.root/'main.py')),patch.object(main,'Memory',side_effect=lambda:Memory(self.root/'memory.db')),patch.object(main,'LanguageModel',FakeEngine),patch('builtins.input',side_effect=['/personalidad','/personalidad 3','/autoconocimiento','Hola','Hoy me encontré un libro interesante.','/exit']),redirect_stdout(out):
            main.main()
        self.assertEqual(len(calls),2)
        self.assertNotIn('Temperamento de Genni:',calls[0][0]['content'])
        self.assertIn(self.profile.expression_context(),calls[1][0]['content'])
        for messages in calls:
            self.assertNotIn(self.profile.context(),messages[0]['content'])
            self.assertNotIn(self.profile.conversation_examples(),messages[0]['content'])
        self.assertNotIn('old_marker',calls[0][0]['content'])
        self.assertIn('Personalidad fundacional cargada',out.getvalue())
        self.assertEqual(identity.read_bytes(),before)
        self.assertEqual((data_dir/'personality.json').read_bytes(),profile_before)
        self.assertEqual(Preferences(self.memory.connection).list(),[])
        self.assertEqual(Beliefs(self.memory.connection).list(),[])

    def test_preference_and_belief_calls_use_profile_and_preserve_approval(self):
        prefs=Preferences(self.memory.connection,self.profile)
        beliefs=Beliefs(self.memory.connection,self.profile)
        candidate={'decision':'preferir','choice':'búho','reason':'Interés por sus características.','strength':'leve','memory_ids':[]}
        with patch('urllib.request.urlopen',return_value=self.response(candidate)) as call:
            pid,_=prefs.explore('animal',['cuervo','búho'],self.engine,self.memory)
            payload=json.loads(call.call_args.args[0].data)
            self.assertIn(self.profile.assessment_context(),payload['messages'][0]['content'])
            self.assertEqual(call.call_count,1)
        self.assertEqual(prefs.list(),[])
        self.assertIn('personality_context',json.loads(prefs.list(pending=True)[0]['context_json']))
        prefs.review(pid,True)
        self.assertEqual(prefs.choose('animal',['cuervo','búho']),('búho',pid))
        candidate={'decision':'proponer','position':'Interpretación provisional.','reason':'Razón de prueba.','uncertainty':'Faltan datos.','confidence':'baja','memory_ids':[]}
        with patch('urllib.request.urlopen',return_value=self.response(candidate)) as call:
            beliefs.reflect('identidad',self.engine,self.memory)
            self.assertIn(self.profile.assessment_context(),json.loads(call.call_args.args[0].data)['messages'][0]['content'])
        self.assertEqual(beliefs.list(),[])
        self.assertIn('personality_context',json.loads(beliefs.list(pending=True)[0]['context_json']))

    def test_meta_evidence(self):
        db=self.memory.connection
        meta=Metacognition(self.memory,Beliefs(db,self.profile),Preferences(db,self.profile),InternalStates(db),CognitiveController(db),self.profile)
        self.assertEqual(meta.snapshot()['personalidad']['influencias'],3)
        report={'observation':'Tengo una base asignada.','uncertainty':'No prueba mi comportamiento.','next_test':'Comparar respuestas.','references':['F']}
        with patch('urllib.request.urlopen',return_value=self.response(report)) as call:
            rid,_=meta.examine('personalidad',self.engine)
            payload = json.loads(call.call_args.args[0].data)
            self.assertNotIn(self.profile.context(),payload['messages'][0]['content'])
            self.assertIn('F',json.loads(payload['messages'][1]['content'])['evidencia'])
        self.assertIn('F',meta.read(rid)['evidence'])
        self.assertEqual(meta.read(rid)['evidence']['F']['version'],'fundacional-01')

    def test_direct_request_and_context_reset(self):
        data_dir = self.root/'data'; data_dir.mkdir()
        (data_dir/'identity.json').write_text(json.dumps({'name':'QGenni','nickname':'Genni'}),encoding='utf-8')
        shutil.copyfile(PROFILE,data_dir/'personality.json')
        self.memory.save_turn('Antiguo comentario','METAFORA_ANTIGUA')
        self.memory.remember('semantica','Glen declaró que prefiere el zorro.')
        calls=[]
        class FakeEngine:
            def generate(self,messages,*,num_predict):
                calls.append((messages,num_predict)); return 'Respuesta nueva.'
        inputs=['/contexto_nuevo','Buenas noches Genni','Genni dime 3 animales, los primeros que se vengan a tu mente','Hablas de forma enredada.','/exit']
        with patch.object(main,'__file__',str(self.root/'main.py')),patch.object(main,'Memory',side_effect=lambda:Memory(self.root/'memory.db')),patch.object(main,'LanguageModel',FakeEngine),patch('builtins.input',side_effect=inputs),redirect_stdout(io.StringIO()):
            main.main()
        self.assertEqual(len(calls),3)
        self.assertEqual(len(calls[0][0]),2)
        self.assertEqual(len(calls[1][0]),2)
        self.assertEqual(calls[1][1],64)
        self.assertIn('modo directo',calls[1][0][0]['content'])
        self.assertNotIn('Temperamento de Genni:',calls[1][0][0]['content'])
        self.assertIn('Respuesta nueva.', [m['content'] for m in calls[2][0]])
        self.assertNotIn('METAFORA_ANTIGUA',str(calls))
        self.assertEqual(self.memory.connection.execute('SELECT COUNT(*) FROM memories').fetchone()[0],8)
        self.assertEqual(len(self.memory.search('zorro')),1)
        self.assertEqual(len(CognitiveController(self.memory.connection).history()),3)

    def test_direct_budget_not_for_contextual_questions(self):
        controller=CognitiveController(self.memory.connection)
        states=InternalStates(self.memory.connection)
        for prompt in ('Dime tres animales','Genni, dime 3 animales, los primeros que se vengan a tu mente','Nombra 3 colores'):
            self.assertEqual(controller.budget(prompt,states.plan(prompt,[])).mode,'directo')
        for prompt in ('Dime tres cosas importantes','Dime tres animales favoritos','Dime tres animales que mencioné antes','Dime tres razones','Dime tres animales y explica por qué'):
            self.assertNotEqual(controller.budget(prompt,states.plan(prompt,[])).mode,'directo')

    def test_metacognition_has_real_dialogue_evidence(self):
        db=self.memory.connection
        mid=self.memory.save_turn('Hablas enredado.','La metáfora era un arte.')
        meta=Metacognition(self.memory,Beliefs(db,self.profile),Preferences(db,self.profile),InternalStates(db),CognitiveController(db),self.profile)
        evidence=meta.evidence('personalidad')
        self.assertEqual(evidence[f'D{mid}']['content'],'Hablas enredado.')
        self.assertEqual(evidence[f'D{mid+1}']['content'],'La metáfora era un arte.')
        self.assertIn('F',evidence)
        report={'observation':'Respondí con una justificación.','uncertainty':'No puedo verificar el motivo.','next_test':'Repetir una solicitud sencilla.','references':[f'D{mid}',f'D{mid+1}']}
        with patch('urllib.request.urlopen',return_value=self.response(report)) as call:
            rid,_=meta.examine('personalidad',self.engine)
            payload=json.loads(call.call_args.args[0].data)
            self.assertIn('sin metáforas',payload['messages'][0]['content'])
            self.assertEqual(json.loads(payload['messages'][1]['content'])['evidencia'][f'D{mid}']['content'],'Hablas enredado.')
        self.assertEqual(meta.read(rid)['evidence'][f'D{mid}']['content'],'Hablas enredado.')

if __name__=='__main__':
    unittest.main()
