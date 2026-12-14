import json
import re
import sqlite3
import unicodedata
from pathlib import Path


MEMORY_TYPES = {"semantica", "episodica", "autobiografica"}
STOP_WORDS = set("a al algo como con cual cuando de del donde el ella en es esa ese esta este fue ha hay la las le lo los me mi mis no o para pero por que quien se si sin sobre son su sus te tiene tu tus un una y ya yo recuerdas recuerdame sabes dime habia era soy".split())


def keywords(text):
    normalized = unicodedata.normalize("NFKD", text.casefold())
    normalized = "".join(c for c in normalized if not unicodedata.combining(c))
    return {word for word in re.findall(r"[a-z0-9]+", normalized)
            if len(word) >= 3 and word not in STOP_WORDS}


STATUS_LABELS = {
    "active": "activo", "obsolete": "obsoleto",
    "questioned": "cuestionado", "invalidated": "invalidado",
}


def normalized(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in text if not unicodedata.combining(c))


# Solo atributos explícitos de valor único. No confundimos gustos múltiples
# ("me gustan...") con un favorito que sustituye al anterior.
FAVORITE = re.compile(
    r"^(?:ahora\s+|actualmente\s+)?mi\s+(.{1,60}?)\s+favorit[oa]s?\s+"
    r"(?:(?:ahora|actualmente)\s+)?(?:es|son)\s+(?:(?:ahora|actualmente)\s+)?(.+)$", re.I)


def favorite_slot(text):
    match = FAVORITE.match(text.strip())
    if not match:
        return None, None
    topic = " ".join(normalized(match[1]).split())
    value = " ".join(normalized(match[2]).strip(" .!¡;:»").split())
    value = re.sub(r"^(?:el|la|los|las|un|una)\s+", "", value)
    if not topic or not value:
        return None, None
    return f"glen:favorito:{topic}", value


def declaration_slot(content):
    match = re.fullmatch(r"Glen declaró: «(.+)»", content, re.S)
    return favorite_slot(match[1]) if match else (None, None)


# Solo reglas conservadoras. Una propuesta no equivale a un hecho verificado.
def classify_candidate(text):
    text = text.strip()
    if not text or len(text) > 330 or "?" in text or "¿" in text:
        return None
    if re.search(r"\b(?:broma|sarcasmo|hipot[eé]tic[oa]|supongamos|imagina|jajaja|fre[ií]r|desconectar)\b", text, re.I):
        return None
    if re.match(r"^(?:mi nombre es|me llamo)\s+", text, re.I):
        kind, subject, category = "semantica", "Glen", "dato_personal_declarado"
    elif FAVORITE.match(text) or re.match(r"^(?:me gusta(?:n)?|prefiero)\s+", text, re.I):
        kind, subject, category = "semantica", "Glen", "preferencia_declarada"
    elif re.match(r"^(?:creo que|pienso que|opino que|considero que)\s+", text, re.I):
        kind, subject, category = "semantica", "Glen", "opinion_declarada"
    elif re.match(r"^(?:hoy\s+)?(?:hemos|he|acabo de|acabamos de)\s+(?:actualizad[oa]|actualizar|cread[oa]|crear|implementad[oa]|implementar|modificad[oa]|modificar)\s+tu\s+", text, re.I):
        kind, subject, category = "autobiografica", "QGenni", "evento_reportado"
    elif re.match(r"^(?:aurora y yo|yo y aurora)\s+(?:desarrollamos|programamos|creamos|actualizamos)\s+tu\s+", text, re.I):
        kind, subject, category = "autobiografica", "QGenni", "evento_reportado"
    else:
        return None
    return {
        "kind": kind, "content": f"Glen declaró: «{text}»",
        "subject": subject, "category": category,
        "participants": ["Glen", "Aurora"] if re.match(r"^(?:aurora y yo|yo y aurora)\b", text, re.I) else [],
    }


class Memory:
    def __init__(self, db_path=None):
        if db_path is None:
            db_path = Path(__file__).resolve().parent / "data" / "memory.db"
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(db_path)
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                timestamp TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS important_memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                content TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'usuario',
                timestamp TEXT DEFAULT CURRENT_TIMESTAMP
            );
        """)
        self.connection.execute("CREATE TABLE IF NOT EXISTS auto_memory_evidence (memory_id INTEGER PRIMARY KEY, quote TEXT NOT NULL)")
        # Migración aditiva: las tablas antiguas y sus filas se conservan.
        with self.connection:
            columns = {row[1] for row in self.connection.execute(
                "PRAGMA table_info(important_memories)")}
            for name, definition in {
                "subject": "TEXT",
                "category": "TEXT NOT NULL DEFAULT 'registro_manual'",
                "participants": "TEXT NOT NULL DEFAULT '[]'",
                "source_message_id": "INTEGER",
                "evidence_type": "TEXT NOT NULL DEFAULT 'declaracion_usuario'",
                "status": "TEXT NOT NULL DEFAULT 'active'",
                "topic_key": "TEXT",
                "topic_value": "TEXT",
                "superseded_by": "INTEGER",
                "updated_at": "TEXT",
            }.items():
                if name not in columns:
                    self.connection.execute(
                        f"ALTER TABLE important_memories ADD COLUMN {name} {definition}")
            self.connection.execute("""
                CREATE TABLE IF NOT EXISTS memory_proposals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    content TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    category TEXT NOT NULL,
                    participants TEXT NOT NULL DEFAULT '[]',
                    source_message_id INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    approved_memory_id INTEGER,
                    timestamp TEXT DEFAULT CURRENT_TIMESTAMP,
                    reviewed_at TEXT
                )
            """)
            self.connection.execute("CREATE INDEX IF NOT EXISTS idx_proposal_status ON memory_proposals(status)")
            self.connection.execute("""
                CREATE TABLE IF NOT EXISTS memory_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    memory_id INTEGER NOT NULL,
                    old_status TEXT,
                    new_status TEXT NOT NULL,
                    related_id INTEGER,
                    reason TEXT NOT NULL,
                    timestamp TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            self.connection.execute("CREATE INDEX IF NOT EXISTS idx_memory_topic ON important_memories(topic_key, status)")
            # Los recuerdos previos permanecen intactos. Solo se etiquetan
            # declaraciones explícitas, sin resolver conflictos antiguos a ciegas.
            for mid, content in self.connection.execute("""
                SELECT id, content FROM important_memories
                WHERE topic_key IS NULL AND category = 'preferencia_declarada'
            """).fetchall():
                key, value = declaration_slot(content)
                if key:
                    self.connection.execute("UPDATE important_memories SET topic_key=?, topic_value=? WHERE id=?", (key, value, mid))


    def save(self, role, content):
        with self.connection:
            self.connection.execute(
                "INSERT INTO memories (role, content) VALUES (?, ?)",
                (role, content)
            )

    def save_turn(self, user_input, answer):
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO memories (role, content) VALUES (?, ?)", ("user", user_input))
            user_id = cursor.lastrowid
            self.connection.execute(
                "INSERT INTO memories (role, content) VALUES (?, ?)", ("assistant", answer))
        return user_id

    def recall(self, limit=8):
        rows = self.connection.execute("""
            SELECT role, content FROM memories
            ORDER BY id DESC LIMIT ?
        """, (limit,)).fetchall()
        return [{"role": role, "content": content}
                for role, content in reversed(rows)]

    def remember(self, kind, content):
        kind = kind.casefold()
        content = content.strip()
        if kind not in MEMORY_TYPES:
            raise ValueError("Tipo de memoria no válido.")
        if not content or len(content) > 400:
            raise ValueError("Escribe un recuerdo de 1 a 400 caracteres.")
        with self.connection:
            key, value = declaration_slot(content)
            if kind == "semantica" and not key:
                key, value = favorite_slot(content)
                if key:
                    content = f"Glen declaró: «{content}»"
            if kind != "semantica":
                key, value = None, None
            duplicate = self.connection.execute("""
                SELECT id FROM important_memories WHERE kind=? AND status='active'
                AND (content=? OR (topic_key=? AND topic_value=?)) ORDER BY id DESC LIMIT 1
            """, (kind, content, key, value)).fetchone()
            if duplicate:
                return duplicate[0]
            mid = self._insert_memory(kind, content, source="usuario", subject="Glen" if key else None,
                                      category="preferencia_declarada" if key else "registro_manual",
                                      key=key, value=value)
            self._consolidate_slot(mid, key, None)
        return mid

    def _event(self, memory_id, old_status, new_status, related_id, reason):
        self.connection.execute("""
            INSERT INTO memory_events (memory_id, old_status, new_status, related_id, reason)
            VALUES (?, ?, ?, ?, ?)
        """, (memory_id, old_status, new_status, related_id, reason))

    def _set_status(self, memory_id, status, related_id=None, reason="revision manual"):
        row = self.connection.execute("SELECT status FROM important_memories WHERE id=?", (memory_id,)).fetchone()
        if not row:
            raise ValueError("No existe ese recuerdo.")
        if status not in STATUS_LABELS:
            raise ValueError("Estado no válido.")
        self.connection.execute("""
            UPDATE important_memories SET status=?, superseded_by=?, updated_at=CURRENT_TIMESTAMP WHERE id=?
        """, (status, related_id, memory_id))
        self._event(memory_id, row[0], status, related_id, reason)

    def change_status(self, memory_id, status):
        if status not in STATUS_LABELS:
            raise ValueError("Estado no válido.")
        with self.connection:
            self._set_status(memory_id, status)
            if status == "active":
                key = self.connection.execute("SELECT topic_key FROM important_memories WHERE id=?", (memory_id,)).fetchone()[0]
                self._consolidate_slot(memory_id, key, None)

    def _insert_memory(self, kind, content, source="Glen", subject=None,
                       category="registro_manual", participants="[]", source_id=None,
                       evidence_type="declaracion_usuario", key=None, value=None):
        cursor = self.connection.execute("""
            INSERT INTO important_memories
                (kind, content, source, subject, category, participants, source_message_id,
                 evidence_type, topic_key, topic_value)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (kind, content, source, subject, category, participants, source_id, evidence_type, key, value))
        mid = cursor.lastrowid
        self._event(mid, None, "active", None, "registro aprobado")
        return mid

    def replace(self, memory_id, content):
        content = content.strip()
        if not content or len(content) > 400:
            raise ValueError("Escribe un recuerdo de 1 a 400 caracteres.")
        with self.connection:
            old = self.connection.execute("SELECT kind, subject, status FROM important_memories WHERE id=?", (memory_id,)).fetchone()
            if not old or old[2] not in {"active", "questioned"}:
                raise ValueError("Solo se puede reemplazar un recuerdo activo o cuestionado.")
            # Texto libre: no heredamos una clave de tema que podría ser incorrecta.
            key, value = declaration_slot(content) if old[0] == "semantica" else (None, None)
            if not key and old[0] == "semantica":
                key, value = favorite_slot(content)
                if key:
                    content = f"Glen declaró: «{content}»"
            mid = self._insert_memory(old[0], content, subject="Glen" if key else None,
                                      category="preferencia_declarada" if key else "registro_corregido",
                                      evidence_type="correccion_usuario", key=key, value=value)
            self._set_status(memory_id, "obsolete", mid, "reemplazo manual")
            if key:
                self._consolidate_slot(mid, key, None)
        return mid

    def _consolidate_slot(self, mid, key, source_id):
        if not key:
            return
        # Evita que aprobar tarde una propuesta antigua la vuelva vigente.
        rows = self.connection.execute("""
            SELECT id, source_message_id FROM important_memories
            WHERE topic_key=? AND status='active' AND id<>?
            ORDER BY id DESC
        """, (key, mid)).fetchall()
        newer = [rid for rid, sid in rows if source_id is not None and sid is not None and sid > source_id]
        if newer:
            self._set_status(mid, "obsolete", newer[0], "declaración anterior a una vigente")
            return
        for rid, _ in rows:
            self._set_status(rid, "obsolete", mid, "nueva declaración aprobada del mismo atributo")

    def search(self, query, limit=3, include_history=False):
        query_words = keywords(query)
        broad = bool(re.fullmatch(r"(?:genni[, ]+)?(?:que (?:sabes|recuerdas|conoces) de mi|que recuerdas sobre mi|que sabes sobre mi|que recuerdas de glen|que sabes de glen)[?.! ]*", normalized(query).strip().lstrip("¿")))
        self_query = bool(re.fullmatch(r"(?:genni[, ]+)?(?:que (?:sabes|recuerdas|conoces) (?:de|sobre) ti(?: misma)?|que recuerdas de tus primeros dias|que has aprendido(?: de mi| conmigo)?|que recuerdas de nuestra (?:historia|relacion))[?.! ]*", normalized(query).strip().lstrip("¿")))
        if not query_words and not include_history and not broad and not self_query:
            return []
        rows = self.connection.execute("""
            SELECT id, kind, content, source, timestamp, subject, category,
                   participants, source_message_id, evidence_type, status, superseded_by,
                   topic_key, topic_value, e.quote
            FROM important_memories i LEFT JOIN auto_memory_evidence e ON e.memory_id=i.id
            WHERE (? OR status='active')
        """, (int(include_history),)).fetchall()
        matches = []
        for row in rows:
            score = len(query_words & keywords(row[2] + ' ' + (row[14] or '')))
            if self_query:
                if row[1] in {'autobiografica','episodica'} and row[5] != 'Glen':
                    matches.append((score + (2 if row[9]=='extraccion_automatica' else 0), row))
            elif score or broad or (include_history and not query_words):
                matches.append((score, row))
        matches.sort(key=lambda item: (item[0], item[1][10] == "active", item[1][9] != 'extraccion_automatica' if not broad and query_words else False, item[1][0]), reverse=True)
        return [{"id": r[0], "kind": r[1], "content": r[2], "source": r[3],
                 "timestamp": r[4], "subject": r[5], "category": r[6],
                 "participants": json.loads(r[7]), "source_message_id": r[8],
                 "evidence_type": r[9], "status": r[10], "superseded_by": r[11],
                 "topic_key": r[12], "topic_value": r[13], "evidence_quote": r[14]}
                for _, r in matches[:limit]]

    def events(self, memory_id):
        return self.connection.execute("""
            SELECT timestamp, old_status, new_status, related_id, reason
            FROM memory_events WHERE memory_id=? ORDER BY id
        """, (memory_id,)).fetchall()

    def propose(self, source_message_id):
        row = self.connection.execute(
            "SELECT role, content FROM memories WHERE id = ?", (source_message_id,)).fetchone()
        if row is None or row[0] != "user":
            return None
        candidate = classify_candidate(row[1])
        if candidate is None:
            return None
        with self.connection:
            duplicate = self.connection.execute("""
                SELECT 1 FROM memory_proposals WHERE kind = ? AND content = ? AND status = 'pending'
                UNION ALL SELECT 1 FROM important_memories WHERE kind = ? AND content = ? AND status = 'active' AND ? = 0
                LIMIT 1
            """, (candidate['kind'], candidate['content'], candidate['kind'], candidate['content'], int(bool(declaration_slot(candidate['content'])[0])))).fetchone()
            if duplicate:
                return None
            cursor = self.connection.execute("""
                INSERT INTO memory_proposals (kind, content, subject, category, participants, source_message_id)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (candidate['kind'], candidate['content'], candidate['subject'], candidate['category'],
                  json.dumps(candidate['participants'], ensure_ascii=False), source_message_id))
        return {"id": cursor.lastrowid, **candidate}

    def pending(self):
        rows = self.connection.execute("""
            SELECT p.id, p.kind, p.content, p.subject, p.category, m.content
            FROM memory_proposals p JOIN memories m ON m.id = p.source_message_id
            WHERE p.status = 'pending' ORDER BY p.id
        """).fetchall()
        return [{"id": r[0], "kind": r[1], "content": r[2], "subject": r[3],
                 "category": r[4], "original": r[5]} for r in rows]

    def approve(self, proposal_id, correction=None):
        with self.connection:
            row = self.connection.execute("""
                SELECT kind, content, subject, category, participants, source_message_id
                FROM memory_proposals WHERE id = ? AND status = 'pending'
            """, (proposal_id,)).fetchone()
            if not row:
                raise ValueError("No existe esa propuesta pendiente.")
            kind, content, subject, category, participants, source_id = row
            evidence_type = "declaracion_usuario"
            if correction is not None:
                content = correction.strip()
                if not content or len(content) > 400:
                    raise ValueError("La corrección debe tener de 1 a 400 caracteres.")
                # No heredamos etiquetas inferidas si Glen reescribe el contenido.
                subject, category, participants = None, "registro_corregido", "[]"
                evidence_type = "correccion_usuario"
            key, value = declaration_slot(content) if kind == "semantica" else (None, None)
            if correction is not None and kind == "semantica" and not key:
                key, value = favorite_slot(content)
                if key:
                    content = f"Glen declaró: «{content}»"
            if key:
                subject, category = "Glen", "preferencia_declarada"
            duplicate = self.connection.execute("""
                SELECT id FROM important_memories WHERE kind=? AND status='active'
                AND (content=? OR (topic_key=? AND topic_value=?)) ORDER BY id DESC LIMIT 1
            """, (kind, content, key, value)).fetchone()
            if duplicate:
                memory_id = duplicate[0]
                if key and source_id is not None:
                    # Una confirmación nueva del mismo valor conserva la vigencia temporal.
                    self.connection.execute("""UPDATE important_memories SET source_message_id=?,
                        updated_at=CURRENT_TIMESTAMP WHERE id=? AND (source_message_id IS NULL OR source_message_id < ?)""",
                        (source_id, memory_id, source_id))
            else:
                memory_id = self._insert_memory(kind, content, subject=subject, category=category,
                    participants=participants, source_id=source_id, evidence_type=evidence_type, key=key, value=value)
                self._consolidate_slot(memory_id, key, source_id)
            self.connection.execute("""
                UPDATE memory_proposals SET status = 'approved', approved_memory_id = ?,
                    reviewed_at = CURRENT_TIMESTAMP WHERE id = ?
            """, (memory_id, proposal_id))
        return memory_id

    def reject(self, proposal_id):
        with self.connection:
            cursor = self.connection.execute("""
                UPDATE memory_proposals SET status = 'rejected', reviewed_at = CURRENT_TIMESTAMP
                WHERE id = ? AND status = 'pending'
            """, (proposal_id,))
            if not cursor.rowcount:
                raise ValueError("No existe esa propuesta pendiente.")

    def close(self):
        self.connection.close()
