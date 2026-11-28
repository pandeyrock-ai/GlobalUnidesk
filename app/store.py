"""SQLite storage: conversation history, leads, processed message ids, handoffs."""
import json
import sqlite3
import time
from pathlib import Path

from . import config


def _conn() -> sqlite3.Connection:
    Path(config.DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(config.DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db() -> None:
    with _conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL,
                ts REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_messages_user ON messages(user, id);
            CREATE TABLE IF NOT EXISTS leads (
                user TEXT PRIMARY KEY, name TEXT, email TEXT, interest TEXT,
                budget TEXT, timeline TEXT, score TEXT, notes TEXT, updated REAL);
            CREATE TABLE IF NOT EXISTS seen (msg_id TEXT PRIMARY KEY, ts REAL);
            CREATE TABLE IF NOT EXISTS handoff (user TEXT PRIMARY KEY, reason TEXT, ts REAL);
            """
        )


def seen_before(msg_id: str) -> bool:
    """Returns True if this WhatsApp message id was already processed (Meta retries)."""
    with _conn() as c:
        try:
            c.execute("INSERT INTO seen VALUES (?, ?)", (msg_id, time.time()))
            return False
        except sqlite3.IntegrityError:
            return True


def add_message(user: str, role: str, content: str) -> None:
    with _conn() as c:
        c.execute("INSERT INTO messages (user, role, content, ts) VALUES (?,?,?,?)",
                  (user, role, content, time.time()))


def history(user: str, limit: int) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            "SELECT role, content FROM messages WHERE user=? ORDER BY id DESC LIMIT ?",
            (user, limit)).fetchall()
    return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]


def save_lead(user: str, **fields) -> dict:
    cols = ["name", "email", "interest", "budget", "timeline", "score", "notes"]
    with _conn() as c:
        row = c.execute("SELECT * FROM leads WHERE user=?", (user,)).fetchone()
        current = dict(row) if row else {"user": user}
        for k in cols:
            if fields.get(k):
                current[k] = fields[k]
        current["updated"] = time.time()
        c.execute(
            "INSERT OR REPLACE INTO leads (user, name, email, interest, budget, timeline, score, notes, updated)"
            " VALUES (:user, :name, :email, :interest, :budget, :timeline, :score, :notes, :updated)",
            {k: current.get(k) for k in ["user", *cols, "updated"]})
    return current


def get_lead(user: str) -> dict | None:
    with _conn() as c:
        row = c.execute("SELECT * FROM leads WHERE user=?", (user,)).fetchone()
    return dict(row) if row else None


def set_handoff(user: str, reason: str) -> None:
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO handoff VALUES (?,?,?)", (user, reason, time.time()))


def in_handoff(user: str) -> bool:
    with _conn() as c:
        return c.execute("SELECT 1 FROM handoff WHERE user=?", (user,)).fetchone() is not None


def clear_handoff(user: str) -> None:
    with _conn() as c:
        c.execute("DELETE FROM handoff WHERE user=?", (user,))


def dump_json() -> str:
    with _conn() as c:
        return json.dumps([dict(r) for r in c.execute("SELECT * FROM leads")], indent=2, default=str)
