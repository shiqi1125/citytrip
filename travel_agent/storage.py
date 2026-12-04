"""Local persistence. Each revision is immutable and retains its evidence world."""
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS plans (id TEXT PRIMARY KEY, created TEXT, parent TEXT, payload TEXT)')
            columns = {r[1] for r in db.execute('PRAGMA table_info(plans)')}
            if 'owner' not in columns:
                db.execute("ALTER TABLE plans ADD COLUMN owner TEXT NOT NULL DEFAULT 'local'")

    def connect(self):
        return sqlite3.connect(self.path, timeout=15)

    def save(self, plan, world, parent=None, owner='local'):
        ident = uuid.uuid4().hex
        created = datetime.now(timezone.utc).isoformat()
        plan.update(id=ident, created_at=created, parent_id=parent)
        with self.connect() as db:
            db.execute('INSERT INTO plans (id,created,parent,payload,owner) VALUES (?,?,?,?,?)', (ident, created, parent, json.dumps({'plan': plan, 'world': world}, ensure_ascii=False), owner))
        return plan

    def get(self, ident, owner='local'):
        with self.connect() as db:
            row = db.execute('SELECT payload FROM plans WHERE id=? AND owner=?', (ident,owner)).fetchone()
        if not row:
            raise KeyError('Plan not found')
        return json.loads(row[0])

    def history(self, owner='local'):
        with self.connect() as db:
            rows = db.execute('SELECT id, created, parent, payload FROM plans WHERE owner=? ORDER BY created DESC LIMIT 30', (owner,)).fetchall()
        return [dict(id=r[0], created_at=r[1], parent_id=r[2], mode=json.loads(r[3])['plan'].get('mode'), status=json.loads(r[3])['plan']['status']) for r in rows]
