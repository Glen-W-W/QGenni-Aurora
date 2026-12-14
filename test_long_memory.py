import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from contextlib import redirect_stdout
from memory import Memory
from long_memory import LongMemory


class LongMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'memory.db'
        self.m = Memory(self.path)
        self.engine = SimpleNamespace(backend='groq')
        self.l = LongMemory(self.m,self.engine)

    def tearDown(self):
        self.m.close(); self.tmp.cleanup()

    def add(self,text):
        return self.m.save_turn(text,'Esto es un texto de asistente, no evidencia.')

    def candidate(self,mid,quote,summary='Glen estudia programación.',cat='proyecto'):
        return dict(id=mid,cita=quote,resumen=summary,categoria=cat)

    def test_auto_is_opt_in_and_provider_specific(self):
        self.assertFalse(self.l.enabled())
        self.l.set_enabled(True)
        self.assertTrue(self.l.enabled())
        self.assertFalse(LongMemory(self.m,SimpleNamespace(backend='local')).enabled())
        self.l.set_enabled(False)
        self.assertFalse(self.l.enabled())

    def test_saves_retrievable_with_evidence_and_survives_restart(self):
        quote='Desde julio estudio programación para cambiar de trabajo.'
        mid=self.add(quote)
        with patch('long_memory.request_extraction',return_value=[self.candidate(mid,quote)]) as api:
            self.assertIn('1 recuerdos',self.l.consolidate())
            self.assertEqual(api.call_args.args[1][0]['texto'],quote)
        self.m.close(); self.m=Memory(self.path)
        self.l=LongMemory(self.m,self.engine)
        r=self.m.search('programación')[0]
        self.assertEqual(r['evidence_type'],'extraccion_automatica')
        self.assertEqual(r['evidence_quote'],quote)
        self.assertIn(quote,self.l.evidence(r['id']))
        self.assertEqual(self.m.search('¿Qué sabes de mí?')[0]['id'],r['id'])
        self.assertEqual(self.m.search('trabajo')[0]['id'],r['id'])
        self.m.change_status(r['id'],'invalidated')
        self.assertEqual(self.m.search('programación'),[])
        self.assertEqual(self.l.list_active(),[])

    def test_does_not_upload_sensitive_turns(self):
        self.add('Mi API key es gsk_abcdefghijklmnop')
        self.add('Mi domicilio es secreto')
        mid=self.add('Estudio programación desde julio.')
        with patch('long_memory.request_extraction',return_value=[]) as api:
            self.l.consolidate()
        self.assertEqual([r['id'] for r in api.call_args.args[1]],[mid])

    def test_invalid_quote_and_unknown_id_are_rejected(self):
        mid=self.add('Estudio programación desde julio.')
        with patch('long_memory.request_extraction',return_value=[self.candidate(mid,'fragmento inventado'),self.candidate(999,'Estudio programación desde julio.')]):
            self.l.consolidate()
        self.assertEqual(self.l.list_active(),[])

    def test_no_revival_of_rejected_proposal(self):
        mid=self.add('Me gusta el té')
        p=self.m.propose(mid); self.m.reject(p['id'])
        with patch('long_memory.request_extraction') as api:
            self.l.consolidate()
        api.assert_not_called()

    def test_failure_preserves_cursor_and_conversation(self):
        mid=self.add('Estudio programación desde julio.')
        c=self.l.config()['cursor']
        with patch('long_memory.request_extraction',side_effect=ValueError('429')):
            with self.assertRaises(ValueError): self.l.consolidate()
        self.assertEqual(self.l.config()['cursor'],c)
        self.assertEqual(self.m.recall(2)[0]['content'],'Estudio programación desde julio.')

    def test_auto_calls_once_after_eight_turns_and_not_again(self):
        self.l.set_enabled(True)
        with patch('long_memory.request_extraction',return_value=[]) as api:
            for i in range(8): self.l.maybe(self.add(f'Estudio tema número {i}'))
            self.l.maybe(self.add('Otro mensaje'))
            api.assert_called_once()
        self.assertEqual(self.l.config()['attempts'],1)

    def test_old_messages_only_with_history_command(self):
        self.m.connection.execute('DELETE FROM long_memory_config'); self.m.connection.commit()
        mid=self.add('Mi proyecto anterior es una novela.')
        self.l=LongMemory(self.m,self.engine)
        with patch('long_memory.request_extraction',return_value=[]) as api:
            self.l.consolidate(); api.assert_not_called()
            self.l.consolidate(historical=True); api.assert_called_once()
            self.assertEqual(api.call_args.args[1][0]['id'],mid)

    def test_remote_uses_validated_utf8_json_transport(self):
        from long_memory import request_extraction
        with patch('long_memory.complete',return_value={'done_reason':'stop','message':{'content':'{"recuerdos":[]}'}}) as api:
            self.assertEqual(request_extraction(self.engine,[{'id':1,'texto':'programación'}]),[])
        self.assertIn('programación',api.call_args.args[0][1]['content'])
        self.assertEqual(api.call_args.kwargs['budget'],900)

    def test_truncated_extraction_never_saves(self):
        from long_memory import request_extraction
        with patch('long_memory.complete',return_value={'done_reason':'length','message':{'content':'{"recuerdos":[]}'}}):
            with self.assertRaises(ValueError): request_extraction(self.engine,[])

if __name__=='__main__': unittest.main()
