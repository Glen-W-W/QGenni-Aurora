"""Estado operativo persistente de QGenni (heurístico, no emocional)."""
import json
import re
import time
from dataclasses import dataclass
from memory import keywords, normalized

BASE = {"curiosidad": .50, "interes": .30, "familiaridad": .20,
        "incertidumbre": .25, "saturacion": .00}
# Semividas en segundos: retorno gradual al valor base en reposo.
HALF_LIFE = {"curiosidad": 1800, "interes": 1800, "familiaridad": 7 * 86400,
             "incertidumbre": 900, "saturacion": 300}


def clamp(value):
    return round(max(0., min(1., value)), 4)


@dataclass(frozen=True)
class Plan:
    at: float
    before: dict
    values: dict
    signals: dict
    recent_limit: int
    memory_limit: int


class InternalStates:
    def __init__(self, connection, clock=time.time):
        self.db = connection
        self.clock = clock
        with self.db:
            self.db.execute('''CREATE TABLE IF NOT EXISTS internal_state (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                values_json TEXT NOT NULL, updated_at REAL NOT NULL
            )''')
            self.db.execute('''CREATE TABLE IF NOT EXISTS internal_state_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_message_id INTEGER NOT NULL UNIQUE,
                at REAL NOT NULL, before_json TEXT NOT NULL,
                after_json TEXT NOT NULL, signals_json TEXT NOT NULL,
                recent_limit INTEGER NOT NULL, memory_limit INTEGER NOT NULL
            )''')
            self.db.execute('INSERT OR IGNORE INTO internal_state VALUES (1,?,?)',
                            (json.dumps(BASE), self.clock()))

    def snapshot(self, now=None):
        now = self.clock() if now is None else now
        raw, updated = self.db.execute('SELECT values_json,updated_at FROM internal_state WHERE singleton=1').fetchone()
        values = json.loads(raw)
        elapsed = max(0., now - updated)
        return {k: clamp(BASE[k] + (values[k]-BASE[k]) * 2 ** (-elapsed/HALF_LIFE[k])) for k in BASE}

    def plan(self, text, recent):
        """Proyecta el estado para el próximo turno, sin escribir en disco."""
        now = self.clock()
        before = self.snapshot(now)
        words = keywords(text)
        prior = set()
        for message in recent:
            if message['role'] == 'user':
                prior.update(keywords(message['content']))
        repetition = len(words & prior) / len(words) if words and prior else 0.
        # No hay evidencia de novedad relativa si aún no existe contexto.
        novelty = 1. - repetition if words and prior else .5
        explicit_doubt = bool(re.search(r'\b(?:no se|no estoy segur[oa]|quizas|tal vez|no entiendo|dudo|contradiccion|no es cierto)\b', normalized(text)))
        values = dict(before)
        if words:
            values['curiosidad'] = clamp(before['curiosidad'] + .12*(novelty-.5))
            # Interés es un indicador de continuidad temática, no gusto por el tema.
            values['interes'] = clamp(.8*before['interes'] + .2*repetition)
        values['familiaridad'] = clamp(before['familiaridad'] + .025)
        values['incertidumbre'] = clamp(.75*before['incertidumbre'] + .25*(.8 if explicit_doubt else BASE['incertidumbre']))
        values['saturacion'] = clamp(before['saturacion'] + .09 + .06*min(len(text)/600, 1.))
        # Efectos reales fuera del modelo. No afecta /buscar ni las aprobaciones.
        recent_limit = 4 if values['saturacion'] >= .65 else 6
        memory_limit = 3 if values['curiosidad'] >= .45 or explicit_doubt else 2
        signals = {'novedad_lexica': round(novelty, 3), 'repeticion_lexica': round(repetition, 3),
                   'duda_explicita': explicit_doubt, 'caracteres': len(text)}
        return Plan(now, before, values, signals, recent_limit, memory_limit)

    def commit(self, plan, user_id):
        """Un solo cambio por turno de usuario completado."""
        with self.db:
            row = self.db.execute('SELECT role FROM memories WHERE id=?', (user_id,)).fetchone()
            if not row or row[0] != 'user':
                raise ValueError('El estado debe referenciar un mensaje real del usuario.')
            cursor = self.db.execute('''INSERT OR IGNORE INTO internal_state_events
                (source_message_id,at,before_json,after_json,signals_json,recent_limit,memory_limit)
                VALUES (?,?,?,?,?,?,?)''', (user_id, plan.at, json.dumps(plan.before), json.dumps(plan.values),
                json.dumps(plan.signals), plan.recent_limit, plan.memory_limit))
            if cursor.rowcount != 1:
                return False
            # La app usa una sola conversación a la vez; no retroceder el reloj.
            self.db.execute('UPDATE internal_state SET values_json=?, updated_at=MAX(updated_at,?) WHERE singleton=1',
                            (json.dumps(plan.values), plan.at))
        return True

    def history(self, limit=10):
        rows = self.db.execute('''SELECT source_message_id,at,before_json,after_json,signals_json,recent_limit,memory_limit
            FROM internal_state_events ORDER BY id DESC LIMIT ?''', (max(1,min(50,limit)),)).fetchall()
        return [{'message_id': r[0], 'at': r[1], 'before': json.loads(r[2]), 'after': json.loads(r[3]),
                 'signals': json.loads(r[4]), 'recent_limit': r[5], 'memory_limit': r[6]} for r in rows]

    @staticmethod
    def context(plan):
        values = {k: round(v, 2) for k, v in plan.values.items()}
        return ('\nESTADO OPERATIVO SIMULADO (datos, no emociones ni prueba de gustos): '
                + json.dumps(values, ensure_ascii=False, separators=(',', ':'))
                + '\nInterés aquí significa repetición temática; incertidumbre es una señal heurística, no una probabilidad de verdad. '
                + ('Sé especialmente prudente con inferencias no confirmadas. ' if values['incertidumbre'] >= .4 else '')
                + ('Evita extenderte innecesariamente. ' if values['saturacion'] >= .65 else '')
                + 'No recites estos valores salvo que se te pregunten. No deduzcas preferencias del usuario como propias.\n')
