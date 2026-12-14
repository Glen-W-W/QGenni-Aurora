import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from memory import Memory
from engine import LanguageModel
from context_optimization import data_section, state_context
from cognition import CognitiveController
from states import InternalStates
import main


class PerformanceTests(unittest.TestCase):
    def test_metrics_real_fields_and_missing(self):
        body = b'{"message":{"content":"Hola."},"done":false}\n{"done":true,"done_reason":"stop","total_duration":4700000000,"load_duration":10000000,"prompt_eval_duration":2700000000,"eval_duration":1900000000,"eval_count":15,"prompt_eval_count":34,"prompt_eval_cached_count":10}\n'
        with patch('urllib.request.urlopen', return_value=io.BytesIO(body)), redirect_stdout(io.StringIO()):
            e = LanguageModel()
            self.assertEqual(e.generate([{'role':'user','content':'Hola'}], num_predict=64), 'Hola.')
        metric = e.performance_history[-1]
        self.assertEqual(metric['ollama_s'], 4.7)
        self.assertEqual(metric['tokens_cache'], 10)
        self.assertEqual(metric['tokens_s'], 15/1.9)
        self.assertIsNotNone(metric['primer_fragmento_s'])
        with patch('urllib.request.urlopen', return_value=io.BytesIO(b'{"done":true}\n')), redirect_stdout(io.StringIO()):
            e.generate([],num_predict=64)
        self.assertIsNone(e.performance_history[-1]['tokens_s'])
        self.assertIsNone(e.performance_history[-1]['primer_fragmento_s'])

    def test_optimized_and_original_real_payloads(self):
        root_source = Path(main.__file__).parent
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); data = root/'data'; data.mkdir()
            for name in ('identity.json', 'personality.json'):
                (data/name).write_bytes((root_source/'data'/name).read_bytes())
            before = {n:(data/n).read_bytes() for n in ('identity.json','personality.json')}
            path = data/'memory.db'
            m = Memory(path)
            m.remember('semantica','Glen prefiere el zorro como animal favorito.')
            m.save_turn('Conversación anterior.', 'Respuesta anterior.')
            m.close()
            calls=[]
            def response(request, timeout):
                calls.append(json.loads(request.data))
                return io.BytesIO(b'{"message":{"content":"Hola."},"done":false}\n{"done":true,"done_reason":"stop","prompt_eval_count":90,"eval_count":3,"eval_duration":1000000000}\n')
            inputs=['/contexto_nuevo','Buenas tardes Genni','/rendimiento','/contexto_motor original','/contexto_nuevo','Buenas tardes Genni',
                    '/contexto_motor optimizado','/contexto_nuevo','Genni, dime tres animales diferentes.', 'Hablemos del animal favorito de Glen.', '¿Cuál es tu estado interno?', '/rendimiento 2','/exit']
            out=io.StringIO()
            with patch.object(main,'__file__',str(root/'main.py')), patch.object(main,'Memory',side_effect=lambda:Memory(path)), patch('builtins.input',side_effect=inputs), patch('urllib.request.urlopen',side_effect=response), redirect_stdout(out):
                main.main()
            self.assertEqual(len(calls),5)
            lengths=[sum(len(m['content']) for m in c['messages']) for c in calls]
            print('Payload characters (optimized greeting, original greeting, list, ordinary, states):',lengths)
            self.assertLess(lengths[0], lengths[1]*.35)
            self.assertEqual(calls[0]['options'],calls[1]['options'])
            self.assertEqual(len(calls[0]['messages']),2)
            self.assertEqual(calls[2]['options']['num_predict'],64)
            self.assertNotIn('RECUERDOS RECUPERADOS',calls[0]['messages'][0]['content'])
            self.assertNotIn('ESTADO OPERATIVO SIMULADO',calls[3]['messages'][0]['content'])
            self.assertIn('zorro',calls[3]['messages'][0]['content'])
            self.assertIn('ESTADO OPERATIVO SIMULADO',calls[4]['messages'][0]['content'])
            self.assertIn('Preparación local:',out.getvalue())
            self.assertIn('contexto optimizado',out.getvalue())
            self.assertIn('90 tokens',out.getvalue())
            for n,b in before.items(): self.assertEqual((data/n).read_bytes(),b)
            m=Memory(path)
            try:
                self.assertEqual(m.connection.execute('SELECT COUNT(*) FROM memories').fetchone()[0],12)
                self.assertEqual(len(m.search('zorro')),1)
            finally: m.close()

    def test_empty_data_and_direct_modes(self):
        self.assertEqual(data_section('datos', []), '')
        with tempfile.TemporaryDirectory() as tmp:
            m=Memory(Path(tmp)/'db')
            try:
                states=InternalStates(m.connection)
                for t in ('Genni, dime tres animales diferentes.', 'Piensa en 3 animales', 'Dime tres colores distintos'):
                    self.assertEqual(CognitiveController.budget(t,states.plan(t,[])).mode,'directo')
                self.assertEqual(CognitiveController.budget('Dime tres animales que te gusten',states.plan('x',[])).mode,'conversacion')
                self.assertEqual(state_context(states,states.plan('Hola',[]),'Hola'),'')
            finally: m.close()


if __name__ == '__main__': unittest.main()
