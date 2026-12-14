import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from memory import Memory
from long_memory import LongMemory, REVIEW_MARKER, day
from engine import LanguageModel
import main

class ContextMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.m=Memory(Path(self.tmp.name)/'memory.db')
        self.l=LongMemory(self.m,SimpleNamespace(backend='groq'))
    def tearDown(self):
        self.m.close(); self.tmp.cleanup()
    def example(self):
        u='Te pones a la defensiva cuando te critico.'
        a='Reaccioné con una explicación densa donde bastaba una broma.'
        mid=self.m.save_turn(u,a)
        return dict(id=mid,cita=u,cita_genni=a,resumen='Genni reconoció que respondió con una explicación excesiva ante una crítica de Glen.',categoria='aprendizaje',tipo='intercambio')
    def test_pair_is_saved_and_retrieved(self):
        item=self.example()
        with patch('long_memory.request_extraction',return_value=[item]) as remote:
            self.assertIn('1 recuerdos',self.l.consolidate())
        self.assertEqual(remote.call_args.args[1][0]['genni'],item['cita_genni'])
        r=self.m.search('¿Qué recuerdas de ti misma?')[0]
        self.assertEqual(r['kind'],'autobiografica')
        self.assertEqual(r['subject'],'QGenni')
        self.assertIn(item['cita_genni'],self.l.evidence(r['id']))
        self.assertIn('no demuestra estados internos',self.l.evidence(r['id']))
    def test_invented_assistant_quote_rejected(self):
        item=self.example(); item['cita_genni']='Una afirmación inventada.'
        with patch('long_memory.request_extraction',return_value=[item]):
            self.assertIn('0 recuerdos',self.l.consolidate())
        self.assertEqual(self.l.list_active(),[])
    def test_assistant_secret_skips_turn(self):
        self.m.save_turn('Una pregunta inocente','Mi API key es gsk_fakeTestKey123456')
        with patch('long_memory.request_extraction') as remote:
            self.l.consolidate()
        remote.assert_not_called()
    def test_early_review_requires_consent_and_respects_quota(self):
        item=self.example()
        with patch('long_memory.request_extraction',return_value=[item]) as remote:
            self.assertIsNone(self.l.maybe(item['id'],requested=True))
            self.l.set_enabled(True)
            self.assertIn('Iniciativa de Genni',self.l.maybe(item['id'],requested=True))
            self.assertIsNone(self.l.maybe(item['id'],requested=True))
            self.m.connection.execute('UPDATE long_memory_config SET day=?, attempts=10',(day(),));self.m.connection.commit()
            self.assertIsNone(self.l.maybe(self.m.save_turn('Otro dato importante','Respuesta'),requested=True))
            remote.assert_called_once()
    def test_migration_reopens_history_preserving_data_and_requires_reauthorization(self):
        item=self.example()
        self.l.set_enabled(True)
        self.m.remember('semantica','Glen prefiere el té.')
        with patch('long_memory.request_extraction',return_value=[]): self.l.consolidate()
        self.m.connection.execute('UPDATE long_memory_config SET review_version=1');self.m.connection.commit()
        upgraded=LongMemory(self.m,SimpleNamespace(backend='groq'))
        self.assertFalse(upgraded.enabled())
        self.assertEqual(upgraded.config()['history_end'],item['id'])
        self.assertEqual(upgraded.config()['history_cursor'],0)
        self.assertEqual(upgraded.config()['cursor'],item['id'])
        self.assertEqual(len(upgraded.list_active()),1)
        upgraded.set_enabled(True)
        self.assertTrue(LongMemory(self.m,SimpleNamespace(backend='groq')).enabled())
    def test_known_records_exclude_inactive_and_sensitive(self):
        mid=self.m.remember('semantica','Glen prefiere el té.')
        self.m.remember('semantica','Glen tiene un domicilio secreto.')
        self.m.remember('semantica','Glen estudia diseño.')
        self.m.change_status(mid,'invalidated')
        self.assertEqual(self.l.known(),[{'texto':'Glen estudia diseño.','estado':'active'}])
    def test_marker_not_visible_and_truncated_marker_does_not_trigger(self):
        with patch.dict(os.environ,{'GENNI_BACKEND':'groq','GROQ_API_KEY':'gsk_fakeTestKey123'}):
            e=LanguageModel();e.memory_signal_enabled=True
            for reason,expected in [('stop',True),('length',False)]:
                result={'message':{'content':'Una respuesta.\n'+REVIEW_MARKER},'done_reason':reason}
                out=io.StringIO()
                with patch('groq_backend.complete',return_value=result),redirect_stdout(out):
                    text=e.generate([{'role':'user','content':'Hola'}])
                self.assertNotIn(REVIEW_MARKER,text+out.getvalue())
                self.assertEqual(e.memory_review_requested,expected)
    def test_main_requests_then_saves_actual_contextual_record(self):
        root=Path(self.tmp.name); (root/'data').mkdir()
        (root/'data'/'identity.json').write_text(json.dumps({'name':'QGenni','nickname':'Genni'}),encoding='utf-8')
        user='Te pones a la defensiva cuando te critico.'
        reply='Reaccioné con una explicación densa donde bastaba una broma.'
        def extract(engine, rows, known):
            return [dict(id=rows[0]['id'],cita=user,cita_genni=reply,resumen='Genni reconoció una explicación excesiva ante una crítica de Glen.',categoria='aprendizaje',tipo='intercambio')]
        def generate(messages,**kwargs):
            self.assertIn(REVIEW_MARKER,messages[0]['content'])
            return {'message':{'content':reply+'\n'+REVIEW_MARKER},'done_reason':'stop'}
        out=io.StringIO()
        with patch.dict(os.environ,{'GENNI_BACKEND':'groq','GROQ_API_KEY':'gsk_fakeTestKey123'}),patch.object(main,'__file__',str(root/'main.py')),patch.object(main,'Memory',side_effect=lambda:Memory(root/'data'/'memory.db')),patch('builtins.input',side_effect=['/memoria_auto activar',user,'/memoria','/exit']),patch('groq_backend.complete',side_effect=generate),patch('long_memory.request_extraction',side_effect=extract),redirect_stdout(out):
            main.main()
        self.assertIn('1 recuerdos automáticos nuevos',out.getvalue())
        self.assertIn('Genni reconoció una explicación excesiva',out.getvalue())
        self.assertNotIn(REVIEW_MARKER,out.getvalue())
        m=Memory(root/'data'/'memory.db')
        try: self.assertEqual(len(m.search('¿Qué recuerdas de ti misma?')),1)
        finally: m.close()

if __name__=='__main__': unittest.main()
