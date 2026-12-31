import json
import re
import sqlite3
from collections import Counter
from contextlib import contextmanager
from math import sqrt
from pathlib import Path
from uuid import uuid4

from .ingest import read_document

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, profile TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY, project TEXT NOT NULL REFERENCES projects,
    filename TEXT NOT NULL, digest TEXT NOT NULL, UNIQUE(project, digest)
);
CREATE TABLE IF NOT EXISTS passages (
    id INTEGER PRIMARY KEY, document INTEGER NOT NULL REFERENCES documents,
    location INTEGER NOT NULL, text TEXT NOT NULL, source_date TEXT, vector TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS passage_search USING fts5(project UNINDEXED, terms);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects
);
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions,
    question TEXT NOT NULL, response TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS edges (
    passage INTEGER NOT NULL REFERENCES passages, subject TEXT NOT NULL,
    relation TEXT NOT NULL, object TEXT NOT NULL, PRIMARY KEY(passage, subject, relation, object)
);
CREATE INDEX IF NOT EXISTS documents_project ON documents(project);
CREATE INDEX IF NOT EXISTS passages_document ON passages(document);
CREATE INDEX IF NOT EXISTS turns_session ON turns(session, id);
CREATE INDEX IF NOT EXISTS edge_subject ON edges(subject);
CREATE INDEX IF NOT EXISTS edge_object ON edges(object);
"""

EVIDENCE = """
SELECT p.id, p.location, p.text, p.source_date, d.filename, d.id AS document_id
FROM passages AS p JOIN documents AS d ON d.id = p.document
"""
RELATIONS = EVIDENCE.replace("SELECT", "SELECT e.subject, e.relation, e.object,", 1) + """
JOIN edges AS e ON e.passage = p.id
"""
RELATION_ORDER = "ORDER BY p.source_date DESC, p.id DESC, e.subject, e.relation, e.object"
TOKEN = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*|[\u3400-\u9fff]+")


def terms(text: str):
    for match in TOKEN.finditer(text.casefold()):
        value = match[0]
        if "\u3400" <= value[0] <= "\u9fff":
            yield from value
            yield from (value[i:i + 2] for i in range(len(value) - 1))
        else:
            yield value


def vector(text: str):
    counts = Counter(terms(text))
    weighted = {term: sqrt(count) * (2 if len(term) > 1 else 0.35) for term, count in counts.items()}
    norm = sqrt(sum(weight * weight for weight in weighted.values())) or 1
    return {term: weight / norm for term, weight in weighted.items()}


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def projects(self):
        with self.connect() as connection:
            return [dict(row) for row in connection.execute("SELECT * FROM projects ORDER BY rowid DESC")]

    def project(self, project):
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM projects WHERE id = ?", (project,)).fetchone()
            return dict(row) if row else None

    def create_project(self, name, profile):
        project = {"id": uuid4().hex, "name": name, "profile": profile}
        with self.connect() as connection:
            connection.execute("INSERT INTO projects VALUES (:id, :name, :profile)", project)
        return project

    def import_document(self, project, filename, body, extract=None):
        name, digest, passages = read_document(filename, body)
        with self.connect() as connection:
            row = connection.execute(
                "SELECT id, filename FROM documents WHERE project = ? AND digest = ?", (project, digest)
            ).fetchone()
        if row:
            return {**dict(row), "passages": len(passages), "duplicate": True}
        extracted = extract(passages) if extract else {}
        with self.connect() as connection:
            cursor = connection.execute(
                "INSERT INTO documents(project, filename, digest) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                (project, name, digest),
            )
            if not cursor.rowcount:
                row = connection.execute(
                    "SELECT id, filename FROM documents WHERE project = ? AND digest = ?", (project, digest)
                ).fetchone()
                return {**dict(row), "passages": len(passages), "duplicate": True}
            document = cursor.lastrowid
            for index, (location, text, day) in enumerate(passages):
                passage = connection.execute(
                    "INSERT INTO passages(document, location, text, source_date, vector) VALUES (?, ?, ?, ?, ?)",
                    (document, location, text, day, json.dumps(vector(text), ensure_ascii=False)),
                ).lastrowid
                connection.execute(
                    "INSERT INTO passage_search(rowid, project, terms) VALUES (?, ?, ?)",
                    (passage, project, " ".join(terms(text))),
                )
                connection.executemany(
                    "INSERT OR IGNORE INTO edges VALUES (?, ?, ?, ?)",
                    [(passage, *edge) for edge in extracted.get(index, [])],
                )
        return {"id": document, "filename": name, "passages": len(passages), "duplicate": False}

    def documents(self, project):
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(
                """SELECT d.id, d.filename, count(p.id) AS passages,
                min(p.source_date) AS first_date, max(p.source_date) AS last_date FROM documents AS d
                JOIN passages AS p ON p.document = d.id WHERE d.project = ? GROUP BY d.id ORDER BY d.id""",
                (project,),
            )]

    def document_page(self, project, document, query, after, anchor, limit):
        with self.connect() as connection:
            file = connection.execute(
                "SELECT id, filename FROM documents WHERE project = ? AND id = ?", (project, document),
            ).fetchone()
            if file is None:
                return None
            if anchor is not None:
                passage = connection.execute(
                    "SELECT id FROM passages WHERE document = ? AND id = ?", (document, anchor),
                ).fetchone()
                if passage is None:
                    return None
                before = connection.execute(
                    """SELECT id FROM passages WHERE document = ? AND id < ?
                    ORDER BY id DESC LIMIT 1 OFFSET ?""", (document, anchor, min(2, limit - 1)),
                ).fetchone()
                after = before["id"] if before else 0
            rows = [dict(row) for row in connection.execute(
                EVIDENCE + """ WHERE d.project = ? AND d.id = ? AND p.id > ?
                AND instr(lower(p.text), lower(?)) > 0 ORDER BY p.id LIMIT ?""",
                (project, document, after, query, limit + 1),
            )]
        return {**dict(file), "passages": rows[:limit], "next_after": rows[limit - 1]["id"] if len(rows) > limit else None}

    def evidence(self, project, passage):
        with self.connect() as connection:
            row = connection.execute(EVIDENCE + " WHERE d.project = ? AND p.id = ?", (project, passage)).fetchone()
            return dict(row) if row else None

    def search(self, project, query, limit=8):
        query_vector = vector(query)
        if not query_vector:
            return []
        query_terms = sorted(query_vector, key=lambda term: -query_vector[term])[:64]
        expression = " OR ".join(f'"{term}"' for term in query_terms)
        with self.connect() as connection:
            rows = connection.execute(
                """SELECT rowid FROM passage_search WHERE passage_search MATCH ? AND project = ?
                ORDER BY rank LIMIT 120""", (expression, project),
            ).fetchall()
            if not rows:
                return []
            positions = {row[0]: index for index, row in enumerate(rows)}
            placeholders = ",".join("?" for _ in positions)
            candidates = connection.execute(
                EVIDENCE.replace("p.source_date,", "p.source_date, p.vector,")
                + f" WHERE d.project = ? AND p.id IN ({placeholders})", (project, *positions)
            )
            results = []
            for row in candidates:
                item = dict(row)
                weights = json.loads(item.pop("vector"))
                similarity = sum(weight * weights.get(term, 0) for term, weight in query_vector.items())
                shared = [term for term in query_terms if len(term) > 1 and term in weights]
                if similarity >= 0.06 and shared:
                    item["score"] = similarity + 0.025 / (1 + positions[item["id"]])
                    results.append(item)
        return sorted(results, key=lambda item: (-item["score"], item["id"]))[:limit]

    def date_range(self, project, start, end):
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(
                EVIDENCE + " WHERE d.project = ? AND p.source_date BETWEEN ? AND ? ORDER BY p.source_date DESC, p.id DESC LIMIT 200",
                (project, start, end),
            )]

    def graph(self, project, query, seeds=(), limit=16):
        with self.connect() as connection:
            rows = [dict(row) for row in connection.execute(
                RELATIONS + " WHERE d.project = ? " + RELATION_ORDER,
                (project,),
            )]
        normalized = query.casefold()
        seed_ids = set(seeds)
        direct = [
            edge for edge in rows
            if any(len(edge[field]) >= 2 and edge[field].casefold() in normalized for field in ("subject", "object"))
        ]
        if not direct:
            direct = [edge for edge in rows if edge["id"] in seed_ids]
        direct = direct[:limit]
        nodes = {edge[field].casefold() for edge in direct for field in ("subject", "object")}
        ranked = direct + [
            edge for edge in rows
            if edge not in direct and any(edge[field].casefold() in nodes for field in ("subject", "object"))
        ]
        return ranked[:2 * limit]

    def relations(self, project, query, relation, offset, limit):
        with self.connect() as connection:
            rows = [dict(row) for row in connection.execute(
                RELATIONS + """ WHERE d.project = ? AND (? = '' OR e.relation = ?)
                AND (instr(lower(e.subject), lower(?)) > 0 OR instr(lower(e.object), lower(?)) > 0)
                """ + RELATION_ORDER + " LIMIT ? OFFSET ?",
                (project, relation, relation, query, query, limit + 1, offset),
            )]
        return {"relations": rows[:limit], "next_offset": offset + limit if len(rows) > limit else None}

    def history(self, project, session):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT id FROM sessions WHERE id = ? AND project = ?", (session, project)
            ).fetchone()
            if not row:
                return None
            rows = connection.execute(
                "SELECT question, response FROM turns WHERE session = ? ORDER BY id DESC LIMIT 8", (session,)
            ).fetchall()
            return [{"question": row["question"], "response": json.loads(row["response"])} for row in reversed(rows)]

    def record(self, project, session, question, response):
        session = session or uuid4().hex
        with self.connect() as connection:
            connection.execute("INSERT INTO sessions VALUES (?, ?) ON CONFLICT DO NOTHING", (session, project))
            connection.execute(
                "INSERT INTO turns(session, question, response) VALUES (?, ?, ?)",
                (session, question, json.dumps(response, ensure_ascii=False)),
            )
        return session
