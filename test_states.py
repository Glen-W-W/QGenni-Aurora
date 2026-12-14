import tempfile
import unittest
from pathlib import Path
from memory import Memory
from states import BASE, InternalStates
from beliefs import Beliefs
from preferences import Preferences


class StateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'memory.db'
        self.memory = Memory(self.path)
        self.now = 1000000.
        self.state = InternalStates(self.memory.connection, lambda: self.now)

    def tearDown(self):
        self.memory.close()
        self.temp.cleanup()

    def turn(self, text):
        plan = self.state.plan(text, self.memory.recall(limit=6))
        mid = self.memory.save_turn(text, 'Respuesta simulada.')
        self.state.commit(plan, mid)
        return plan, mid

    def test_persistence_and_no_duplicate(self):
        plan, mid = self.turn('Hablemos de astronomía.')
        self.assertFalse(self.state.commit(plan, mid))
        self.memory.close()
        self.memory = Memory(self.path)
        self.state = InternalStates(self.memory.connection, lambda: self.now)
        self.assertEqual(self.state.snapshot(), plan.values)
        self.assertEqual(len(self.state.history()), 1)
        self.assertEqual(len(self.memory.recall()), 2)

    def test_decay_and_bounds(self):
        for _ in range(20):
            self.turn('Quizás no entiendo la astronomía.')
        snapshot = self.state.snapshot()
        self.assertTrue(all(0 <= x <= 1 for x in snapshot.values()))
        self.assertGreater(snapshot['saturacion'], .65)
        self.now += 300
        self.assertAlmostEqual(self.state.snapshot()['saturacion'], snapshot['saturacion']/2, places=3)
        self.now += 365*86400
        self.assertEqual(self.state.snapshot(), BASE)

    def test_context_budget(self):
        first, _ = self.turn('Astronomía y planetas')
        self.assertEqual(first.recent_limit, 6)
        for _ in range(10):
            later, _ = self.turn('Astronomía y planetas')
        self.assertEqual(later.recent_limit, 4)
        self.assertEqual(later.memory_limit, 2)
        self.assertGreater(later.values['interes'], first.values['interes'])
        novel = self.state.plan('Pintura escultura arquitectura', self.memory.recall(6))
        self.assertGreater(novel.values['curiosidad'], later.values['curiosidad'])
        self.assertIn('no emociones', self.state.context(novel))

    def test_read_only_and_no_preference_side_effect(self):
        b = Beliefs(self.memory.connection)
        p = Preferences(self.memory.connection)
        old_id = self.memory.remember('semantica','Glen declaró: «Mi animal favorito es el cuervo.»')
        self.state.plan('Mi favorito es el zorro.', [])
        self.assertEqual(self.state.snapshot(), BASE)
        self.assertEqual(self.state.history(), [])
        self.turn('Mi favorito es el zorro.')
        self.assertEqual(p.list(), [])
        self.assertEqual(b.list(), [])
        self.assertEqual(self.memory.search('cuervo')[0]['id'], old_id)
        with self.assertRaises(ValueError):
            self.state.commit(self.state.plan('hola', []), 999)

    def test_clock_backwards(self):
        plan, _ = self.turn('hola')
        self.now -= 600
        self.assertEqual(self.state.snapshot(), plan.values)


if __name__ == '__main__':
    unittest.main()
