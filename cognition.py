"""Enrutamiento y presupuesto de QGenni. No modifica identidad ni personalidad."""
from dataclasses import dataclass, replace
from response_profiles import current_profile, token_budget, PROFILES
import re
from memory import normalized
from preferences import check_options


@dataclass(frozen=True)
class Route:
    mode: str
    argument: str = ''


@dataclass(frozen=True)
class Budget:
    mode: str
    tokens: int
    recent: int
    memories: int
    beliefs: int
    preferences: int
    reason: str


class CognitiveController:
    def __init__(self, connection):
        self.db = connection
        with self.db:
            self.db.execute('''CREATE TABLE IF NOT EXISTS cognitive_events (
                id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL UNIQUE,
                mode TEXT NOT NULL, token_budget INTEGER NOT NULL,
                recent_count INTEGER NOT NULL, memory_count INTEGER NOT NULL,
                belief_count INTEGER NOT NULL, preference_count INTEGER NOT NULL,
                reason TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )''')

    @staticmethod
    def route(text):
        """Solo órdenes explícitas y estrechas. Una charla no cambia registros."""
        text = text.strip()
        match = re.fullmatch(r'(?:genni,\s*)?reflexiona sobre\s+(.{1,120}?)\s*[.?!]?', text, re.I)
        if match:
            return Route('reflexionar', match[1].strip())
        match = re.fullmatch(r'(?:genni,\s*)?(elige|explora)\s+(?:un[a]?\s+)?([^|,\n]{1,80}?)\s+entre\s+(.{1,410}?)\s*[.?!]?', text, re.I)
        if match:
            category = match[2].strip()
            options = re.split(r'\s*(?:,\s*(?:y\s+)?|\s+y\s+|\s+o\s+)\s*', match[3].strip(), flags=re.I)
            try:
                category, options = check_options(category, options)
            except ValueError:
                return Route('chat')
            if any('|' in s for s in options):
                return Route('chat')
            return Route('elegir' if match[1].casefold() == 'elige' else 'explorar', ' | '.join([category, *options]))
        return Route('chat')

    @staticmethod
    def budget(text, state):
        base = CognitiveController._base_budget(text, state)
        profile = current_profile()
        if profile == 'auto':
            return base
        return replace(base, tokens=token_budget(base.tokens, base.mode, profile),
                       reason=base.reason + ' | perfil ' + PROFILES[profile][0])

    @staticmethod
    def _base_budget(text, state):
        plain = normalized(text).strip(' .!?¿¡,')
        if re.fullmatch(r'(?:hola|buenas|buenos dias|buenas tardes|buenas noches|hey|gracias|hasta luego|adios)(?:,? genni)?', plain):
            return Budget('breve', 64, min(2,state.recent_limit), 0, 0, 0, 'saludo o despedida simple')
        # Una comparación de Genni no necesita los gustos registrados de Glen.
        # Solo reconocer formulaciones estrechas, no preguntas sobre el usuario.
        if re.fullmatch(r'(?:genni[, ]+)?(?:dime )?(?:que [a-z]+ prefieres|cual prefieres|cual elegirias|que [a-z]+ elegirias) entre .{1,300}', plain):
            return Budget('eleccion_provisional', 96, 0, 0, 0, 2, 'comparación explícita de alternativas')
        if re.fullmatch(r'(?:genni[, ]+)?(?:y )?(?:cual elegirias para conocer mejor|cual prefieres|cual elegirias)', plain):
            return Budget('eleccion_provisional', 96, min(2,state.recent_limit), 0, 0, 2, 'elección sobre el turno anterior')
        # Peticiones de enumeración independiente: no eliminar contexto de
        # preguntas ambiguas como «dime tres cosas importantes».
        short_list = re.fullmatch(
            r'(?:genni[, ]+)?(?:dime|nombra|menciona|di|piensa en) (?:[1-9]|10|un|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez) '
            r'([a-z]+(?: [a-z]+)?)(?:,? ((?:los|las) primer(?:os|as) que se (?:te )?vengan a (?:la|tu) mente))?', plain)
        if short_list:
            category, spontaneous = short_list.groups()
            category = re.sub(r" (?:diferentes|distintos|distintas)$", "", category)
            independent = {'animales','colores','frutas','verduras','flores','paises','ciudades','numeros','aves','insectos','arboles','planetas','palabras'}
            if (category in independent or spontaneous) and not re.search(
                    r'\b(?:recuerda|recuerdos|dije|dijiste|antes|porque|razones|explica|prefieres|favoritos|favoritas)\b', category):
                return Budget('directo', 64, 0, 0, 0, 0, 'lista breve explícita')
        if re.search(r'\b(?:analiza|argumenta|profundiza|detalladamente|paso a paso|explica en detalle)\b', plain):
            return Budget('analisis', 384, state.recent_limit, state.memory_limit, 2, 2, 'petición explícita de profundidad')
        if state.values['saturacion'] >= .65:
            return Budget('conversacion', 128, state.recent_limit, state.memory_limit, 2, 2, 'saturación alta; contexto reducido')
        return Budget('conversacion', 192, state.recent_limit, state.memory_limit, 2, 2, 'interacción ordinaria')

    @staticmethod
    def context(budget):
        return ('\nPRESUPUESTO OPERATIVO: modo ' + budget.mode + '. '
                + ('Devuelve exactamente la cantidad solicitada de elementos distintos, sin repetir, justificar, interpretar ni añadir preguntas.' if budget.mode == 'directo' else
                   'Responde al saludo o despedida en una o dos frases naturales; evita fórmulas automáticas de servicio.' if budget.mode == 'breve' else
                   'Elige entre las opciones mencionadas según lo que te interesaría conocer, salvo que se pida otro criterio. Si ninguna destaca, dilo. Puedes usar una preferencia autorizada compatible. Responde en una o dos frases; no hace falta un favorito permanente ni preguntar por el criterio. No introduzcas opciones ajenas.' if budget.mode == 'eleccion_provisional' else
                   'Desarrolla la explicación solicitada sin redundancias.' if budget.mode == 'analisis' else
                   'Conversa con naturalidad. Si te piden algo simple, basta una respuesta sencilla. Reconoce el juego, la ironía y las exageraciones cuando el contexto los sugiera. Puedes preguntar o ampliar si aporta algo; evita fórmulas de servicio y explicaciones de tu propio tono por costumbre.') + (' Prioriza una respuesta breve y completa dentro del presupuesto disponible.' if current_profile() == 'fast' and budget.mode in {'conversacion', 'analisis'} else '') + '\n')

    def record(self, mid, budget, recent, memories, beliefs, preferences):
        with self.db:
            self.db.execute('''INSERT OR IGNORE INTO cognitive_events
                (message_id,mode,token_budget,recent_count,memory_count,belief_count,preference_count,reason)
                VALUES (?,?,?,?,?,?,?,?)''', (mid,budget.mode,budget.tokens,recent,memories,beliefs,preferences,budget.reason))

    def history(self, limit=5):
        cursor = self.db.execute('SELECT * FROM cognitive_events ORDER BY id DESC LIMIT ?', (max(1,min(50,limit)),))
        cols = [c[0] for c in cursor.description]
        return [dict(zip(cols,row)) for row in cursor.fetchall()]
