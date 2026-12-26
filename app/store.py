"""SQLite storage: conversation history, leads, processed message ids, handoffs."""
import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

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
            -- Kept apart from handoff so the previous version of the bot can still run on this database.
            CREATE TABLE IF NOT EXISTS handoff_state (
                user TEXT PRIMARY KEY, alerted INTEGER DEFAULT 1, replied_ts REAL, away_ts REAL);
            CREATE TABLE IF NOT EXISTS sent (msg_id TEXT PRIMARY KEY, kind TEXT, user TEXT, text TEXT, ts REAL);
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
        c.execute("DELETE FROM handoff_state WHERE user=?", (user,))


def get_state(user: str) -> dict:
    with _conn() as c:
        row = c.execute("SELECT * FROM handoff_state WHERE user=?", (user,)).fetchone()
    return dict(row) if row else {}


def set_state(user: str, **fields) -> None:
    """Updates alerted, replied_ts or away_ts for a chat that a person is handling."""
    with _conn() as c:
        c.execute("INSERT OR IGNORE INTO handoff_state (user) VALUES (?)", (user,))
        for k in ("alerted", "replied_ts", "away_ts"):
            if k in fields:
                c.execute(f"UPDATE handoff_state SET {k}=? WHERE user=?", (fields[k], user))


def open_handoffs() -> list[dict]:
    with _conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT h.user, h.reason, l.name, s.replied_ts FROM handoff h LEFT JOIN leads l ON l.user=h.user"
            " LEFT JOIN handoff_state s ON s.user=h.user ORDER BY s.replied_ts IS NOT NULL, h.ts")]


def undelivered() -> list[tuple[str, str]]:
    """Open chats whose last staff alert did not arrive."""
    with _conn() as c:
        return [tuple(r) for r in c.execute(
            "SELECT h.user, h.reason FROM handoff h JOIN handoff_state s ON s.user=h.user WHERE s.alerted=0 ORDER BY h.ts")]


def last_message_ts(user: str) -> float | None:
    with _conn() as c:
        return c.execute("SELECT MAX(ts) FROM messages WHERE user=?", (user,)).fetchone()[0]


def last_user_ts(user: str) -> float | None:
    with _conn() as c:
        return c.execute("SELECT MAX(ts) FROM messages WHERE user=? AND role='user'", (user,)).fetchone()[0]


def add_sent(msg_id: str, kind: str, user: str, text: str) -> None:
    with _conn() as c:
        c.execute("INSERT OR IGNORE INTO sent VALUES (?,?,?,?,?)", (msg_id, kind, user, text, time.time()))


def get_sent(msg_id: str) -> dict | None:
    with _conn() as c:
        row = c.execute("SELECT * FROM sent WHERE msg_id=?", (msg_id,)).fetchone()
    return dict(row) if row else None


def alert_user(msg_id: str) -> str | None:
    """The customer an alert was about, so staff can answer by replying to it."""
    row = get_sent(msg_id)
    return (row["user"] or None) if row and row["kind"] == "alert" else None


def sent_this_month() -> int:
    month = datetime.now(ZoneInfo(config.TIMEZONE)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM sent WHERE ts>=?", (month.timestamp(),)).fetchone()[0]


def dump_json() -> str:
    with _conn() as c:
        return json.dumps([dict(r) for r in c.execute("SELECT * FROM leads")], indent=2, default=str)
