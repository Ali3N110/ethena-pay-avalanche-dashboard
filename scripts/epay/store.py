"""Working database. It holds one row per token transfer, so it is per-account data: it lives outside the repo,
is encrypted before it enters the Actions cache, and is never committed, uploaded or logged."""
import os
import sqlite3
import tempfile

SCHEMA = """
CREATE TABLE IF NOT EXISTS addr(id INTEGER PRIMARY KEY, a TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS xfer(tok INT, block INT, li INT, ts INT, f INT, t INT, v TEXT, PRIMARY KEY(tok, block, li)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS acct(id INTEGER PRIMARY KEY, ts INT, pilot INT);
CREATE TABLE IF NOT EXISTS settle(block INT, li INT, ts INT, usde TEXT, usdc TEXT, PRIMARY KEY(block, li));
CREATE TABLE IF NOT EXISTS stream(name TEXT PRIMARY KEY, done INT);
CREATE TABLE IF NOT EXISTS price(day TEXT PRIMARY KEY, block INT, v TEXT);
"""


def default_path():
    return os.environ.get("EPAY_STATE") or os.path.join(tempfile.gettempdir(), "epay-state", "state.sqlite")


class Store:
    def __init__(self, path):
        repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        if path != ":memory:":
            path = os.path.abspath(path)
            if os.path.commonprefix([os.path.normcase(path), os.path.normcase(repo) + os.sep]) == os.path.normcase(repo) + os.sep:
                raise ValueError("the working database must live outside the repository")
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        self.ids = {a: i for i, a in self.db.execute("SELECT id, a FROM addr")}

    def id(self, a):
        a = a.lower()
        if a not in self.ids:
            self.ids[a] = self.db.execute("INSERT INTO addr(a) VALUES(?)", (a,)).lastrowid
        return self.ids[a]

    def done(self, name, default):
        r = self.db.execute("SELECT done FROM stream WHERE name=?", (name,)).fetchone()
        return r[0] if r else default

    def set_done(self, name, block):
        self.db.execute("INSERT INTO stream VALUES(?,?) ON CONFLICT(name) DO UPDATE SET done=excluded.done", (name, block))
        self.db.commit()

    def ok(self):
        return self.db.execute("PRAGMA quick_check").fetchone()[0] == "ok"