import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from memory import Memory
from beliefs import Beliefs
from preferences import Preferences
from states import InternalStates
from cognition import CognitiveController
from metacognition import Metacognition
import main


class MetacognitionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.path = self.root / 'memory.db'
        self.memory = Memory(self.path)
        self.beliefs = Beliefs(self.memory.connection)
        self.prefs = Preferences(self.memory.connection)
        self.states = InternalStates(self.memory.connection)
        self.controller = CognitiveController(self.memory.connection)
        self.meta = Metacognition(self.memory,self.beliefs,self.prefs,self.states,self.controller)
        self.engine = SimpleNamespace(model='qwen3.5:4b',url='http://localhost:11434/api/chat')
        self.mid = self.memory.remember('autobiografica','Genni recibió su nombre de Glen.')
        self.report = {'observation':'Hay un recuerdo registrado.', 'uncertainty':'No demuestra conciencia.', 'next_test':'Consultar el registro tras reiniciar.', 'references':['S',f'R{self.mid}']}

    def tearDown(self):
        self.memory.close()
        self.tmp.cleanup()

    def response(self, report, reason='stop'):
        return io.BytesIO(json.dumps({'message':{'content':json.dumps(report)}, 'done':True,'done_reason':reason}).encode())

    def test_snapshot_counts_and_read_only(self):
        before = self.memory.connection.total_changes
        with patch('urllib.request.urlopen') as call:
            s = self.meta.snapshot()
            self.assertEqual(s['recuerdos'], {'active':1})
            self.assertEqual(s['preferencias'], {})
            self.assertEqual(s['conflictos_explicitos_activos'],0)
            self.assertIn(f'R{self.mid}', self.meta.evidence())
            call.assert_not_called()
        self.assertEqual(self.memory.connection.total_changes,before)

    def test_report_persistence_and_evidence_frozen(self):
        with patch('urllib.request.urlopen', return_value=self.response(self.report)) as call:
            rid, report = self.meta.examine('nombre',self.engine)
            payload = json.loads(call.call_args.args[0].data)
        self.assertFalse(payload['think'])
        self.assertEqual(payload['options']['num_predict'],360)
        self.assertEqual(report,self.report)
        self.memory.change_status(self.mid,'questioned')
        m = Memory(self.path)
        try:
            meta = Metacognition(m,Beliefs(m.connection),Preferences(m.connection),InternalStates(m.connection),CognitiveController(m.connection))
            self.assertEqual(meta.history()[0][0],rid)
            self.assertEqual(meta.read(rid)['evidence'][f'R{self.mid}']['status'],'active')
            self.assertEqual(meta.snapshot()['recuerdos'],{'questioned':1})
        finally:
            m.close()

    def test_invalid_reference_does_not_write(self):
        bad = dict(self.report,references=['C999'])
        with patch('urllib.request.urlopen',return_value=self.response(bad)):
            with self.assertRaises(ValueError):
                self.meta.examine('',self.engine)
        self.assertEqual(self.meta.history(),[])

    def test_truncated_and_bad_format(self):
        for report,reason in [(self.report,'length'), ({'observation':'hola'},'stop')]:
            with patch('urllib.request.urlopen',return_value=self.response(report,reason)):
                with self.assertRaises(ValueError):
                    self.meta.examine('',self.engine)
        self.assertEqual(self.meta.history(),[])

    def test_report_only_changes_diary(self):
        before = self.meta.snapshot()
        with patch('urllib.request.urlopen',return_value=self.response(self.report)):
            self.meta.examine('',self.engine)
        after = self.meta.snapshot()
        self.assertEqual(after.pop('autoexamenes'),1)
        before.pop('autoexamenes')
        self.assertEqual(before,after)
        self.assertEqual(self.states.history(),[])
        self.assertEqual(self.controller.history(),[])

    def test_cli(self):
        (self.root/'data').mkdir()
        identity = self.root/'data'/'identity.json'
        identity.write_text(json.dumps({'name':'QGenni','nickname':'Genni'}),encoding='utf-8')
        original = identity.read_bytes()
        out = io.StringIO()
        with patch.object(main,'__file__',str(self.root/'main.py')), patch.object(main,'Memory',side_effect=lambda: Memory(self.path)), patch.object(main,'LanguageModel',return_value=self.engine), patch('urllib.request.urlopen',return_value=self.response(self.report)) as call, patch('builtins.input',side_effect=['/autoconocimiento','/autoexaminar','/diario_reflexion','/ver_reflexion 1','/exit']), redirect_stdout(out):
            main.main()
        self.assertEqual(call.call_count,1)
        self.assertIn('Autoexamen A#1',out.getvalue())
        self.assertIn('interpretación provisional',out.getvalue())
        self.assertEqual(identity.read_bytes(),original)
        self.assertEqual(len(self.meta.history()),1)


if __name__=='__main__':
    unittest.main()
