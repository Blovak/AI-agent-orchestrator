import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    """SQLite is the canonical audit log; JSONL is generated on export."""

    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        directory.chmod(0o700)
        self.path = directory / "orchestrator.sqlite3"
        self.db = sqlite3.connect(self.path)
        self.path.chmod(0o600)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, title TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, conversation_id TEXT, body TEXT);
        CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, timestamp TEXT, conversation_id TEXT, kind TEXT, payload TEXT);
        CREATE INDEX IF NOT EXISTS events_conversation ON events(conversation_id, id);
        """)
        self.db.commit()

    def event(self, conversation_id: str | None, kind: str, payload: Any):
        self.db.execute("INSERT INTO events(timestamp,conversation_id,kind,payload) VALUES (?,?,?,?)",
                        (now(), conversation_id, kind, json.dumps(payload, ensure_ascii=False)))
        self.db.commit()

    def create(self):
        cid = uuid.uuid4().hex
        self.db.execute("INSERT INTO conversations VALUES (?,?,?)", (cid, "Nová konverzace", now()))
        self.db.commit()
        self.event(cid, "conversation.created", {})
        return cid

    def conversations(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM conversations ORDER BY created_at DESC")]

    def exists(self, cid):
        return self.db.execute("SELECT 1 FROM conversations WHERE id=?", (cid,)).fetchone() is not None

    def message(self, cid, body):
        self.db.execute("INSERT INTO messages(conversation_id,body) VALUES (?,?)", (cid, json.dumps(body, ensure_ascii=False)))
        if body["role"] == "user":
            self.db.execute("UPDATE conversations SET title=? WHERE id=? AND title='Nová konverzace'", (body["content"][:70], cid))
        self.db.commit()
        self.event(cid, "chat." + body["role"], body)

    def messages(self, cid):
        return [json.loads(r[0]) for r in self.db.execute("SELECT body FROM messages WHERE conversation_id=? ORDER BY id", (cid,))]

    def events(self, cid, after=0, limit=250):
        return [dict(r) | {"payload": json.loads(r["payload"])} for r in self.db.execute(
            "SELECT * FROM events WHERE conversation_id=? AND id>? ORDER BY id LIMIT ?", (cid, after, limit))]

    def export(self, cid):
        for row in self.db.execute("SELECT * FROM events WHERE conversation_id=? ORDER BY id", (cid,)):
            yield json.dumps(dict(row) | {"payload": json.loads(row["payload"])}, ensure_ascii=False) + "\n"

    def close(self):
        self.db.close()
