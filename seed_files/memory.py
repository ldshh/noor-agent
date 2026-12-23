"""Persistent memory: tasks, lessons, facts, skills (SQLite, stdlib only)."""
import sqlite3, time, json, os

DB = os.path.join(os.path.dirname(__file__), "..", "data", "memory.db")

class Memory:
    def __init__(self, path=None):
        self.path = os.path.abspath(path or DB)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, ts REAL, request TEXT,
            plan TEXT, result TEXT, success INTEGER, score REAL);
        CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY, ts REAL, topic TEXT, lesson TEXT);
        CREATE TABLE IF NOT EXISTS facts(id INTEGER PRIMARY KEY, ts REAL, key TEXT UNIQUE, value TEXT);
        CREATE TABLE IF NOT EXISTS skills(id INTEGER PRIMARY KEY, name TEXT UNIQUE,
            uses INTEGER DEFAULT 0, wins INTEGER DEFAULT 0, notes TEXT DEFAULT '');
        """)
        self.db.commit()

    def log_task(self, request, plan, result, success, score):
        self.db.execute("INSERT INTO tasks VALUES(NULL,?,?,?,?,?,?)",
            (time.time(), request, json.dumps(plan, ensure_ascii=False), result[:4000],
             1 if success else 0, score)); self.db.commit()

    def add_lesson(self, topic, lesson):
        self.db.execute("INSERT INTO lessons VALUES(NULL,?,?,?)", (time.time(), topic, lesson))
        self.db.commit()

    def lessons(self, limit=20):
        return self.db.execute("SELECT topic,lesson FROM lessons ORDER BY id DESC LIMIT ?",
            (limit,)).fetchall()

    def remember(self, key, value):
        self.db.execute("INSERT INTO facts VALUES(NULL,?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, ts=excluded.ts",
            (time.time(), key, value)); self.db.commit()

    def recall(self, key):
        r = self.db.execute("SELECT value FROM facts WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def skill_result(self, name, win):
        self.db.execute("INSERT INTO skills(name,uses,wins) VALUES(?,1,?) "
            "ON CONFLICT(name) DO UPDATE SET uses=uses+1, wins=wins+excluded.wins",
            (name, 1 if win else 0)); self.db.commit()

    def stats(self):
        t = self.db.execute("SELECT COUNT(*), COALESCE(SUM(success),0) FROM tasks").fetchone()
        s = self.db.execute("SELECT name,uses,wins FROM skills ORDER BY uses DESC").fetchall()
        return {"tasks": t[0], "successes": t[1], "skills": s,
                "lessons": self.db.execute("SELECT COUNT(*) FROM lessons").fetchone()[0]}
