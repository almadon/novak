"""Holding a destructive action until the person says yes.

The call is parked with its real arguments, the person is told, and the
requesting call waits (up to a timeout) for the answer. Approve runs it; deny
or silence does not. The link in the notification carries an unguessable
token, the same capability model as ingest's review page; the port is meant to
be tailnet-only.
"""
import json
import secrets
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS approvals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  token TEXT UNIQUE NOT NULL,
  person TEXT NOT NULL,
  entry TEXT NOT NULL,
  tool TEXT NOT NULL,
  args TEXT,
  status TEXT NOT NULL DEFAULT 'pending',
  created_at INTEGER NOT NULL,
  decided_at INTEGER
);
"""
# Added for queued requests (a request nobody answered in time that may still be answered later).
MIGRATE = ("fingerprint TEXT", "queued_until INTEGER", "outcome TEXT", "finished_at INTEGER")


class Approvals:
    def __init__(self, path: str, clock=time.time):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.events: dict[int, threading.Event] = {}
        self.clock = clock
        with self.lock:
            self.db.executescript(SCHEMA)
            have = {r["name"] for r in self.db.execute("PRAGMA table_info(approvals)")}
            for col in MIGRATE:
                if col.split()[0] not in have:
                    self.db.execute(f"ALTER TABLE approvals ADD COLUMN {col}")
            # Anything still pending belonged to a call that died with the last process. A queued request
            # did not: nobody is waiting on it, so it survives a restart.
            self.db.execute("UPDATE approvals SET status='expired' WHERE status='pending'")
            # One that was running when the process died may or may not have finished: say so, never retry.
            self.db.execute("UPDATE approvals SET outcome='unknown: the gateway restarted while it ran', finished_at=? "
                            "WHERE outcome='running'", (int(self.clock()),))
            self.db.commit()

    def create(self, person, entry, tool, args) -> dict:
        token = secrets.token_urlsafe(24)
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO approvals(token,person,entry,tool,args,created_at) VALUES(?,?,?,?,?,?)",
                (token, person, entry, tool, json.dumps(args or {}), int(self.clock())))
            self.db.commit()
            self.events[cur.lastrowid] = threading.Event()
            return self.get(cur.lastrowid)

    def get(self, aid):
        with self.lock:
            row = self.db.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
        return dict(row) if row else None

    def by_token(self, token):
        with self.lock:
            row = self.db.execute("SELECT * FROM approvals WHERE token=?", (token,)).fetchone()
        return dict(row) if row else None

    def settle(self, aid, approve: bool):
        """Records the decision and returns what the request was before it ('pending' or 'queued'), or None
        if it can no longer be decided. A decision can only be made once, and a queued request only until
        its time is up."""
        now = int(self.clock())
        with self.lock:
            self.expire_queued()
            row = self.db.execute("SELECT status FROM approvals WHERE id=?", (aid,)).fetchone()
            cur = self.db.execute(
                "UPDATE approvals SET status=?, decided_at=? WHERE id=? AND status IN ('pending','queued')",
                ("approved" if approve else "denied", now, aid))
            self.db.commit()
            changed = cur.rowcount == 1
        if changed and aid in self.events:
            self.events[aid].set()
        return row["status"] if changed else None

    def decide(self, aid, approve: bool) -> bool:
        """True if this call made the decision (it can only be made once)."""
        return self.settle(aid, approve) is not None

    def decide_unsent(self, aid):
        """No one could be asked: close the request now instead of letting it run out its timeout."""
        with self.lock:
            self.db.execute("UPDATE approvals SET status='expired', decided_at=? WHERE id=? AND status='pending'",
                            (int(self.clock()), aid))
            self.db.commit()
        self.events.pop(aid, None)

    def expire_queued(self):
        with self.lock:
            self.db.execute("UPDATE approvals SET status='expired' WHERE status='queued' AND queued_until<?",
                            (int(self.clock()),))
            self.db.commit()

    def find_queued(self, person, entry, tool, args):
        """An identical request already waiting, so a repeat does not add another."""
        self.expire_queued()
        with self.lock:
            row = self.db.execute(
                "SELECT * FROM approvals WHERE status='queued' AND person=? AND entry=? AND tool=? AND args=?",
                (person, entry, tool, json.dumps(args or {}))).fetchone()
        return dict(row) if row else None

    def queued_count(self, person) -> int:
        self.expire_queued()
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM approvals WHERE status='queued' AND person=?",
                                   (person,)).fetchone()[0]

    def claim(self, aid) -> bool:
        """Takes the one chance to run an approved, queued request."""
        with self.lock:
            cur = self.db.execute("UPDATE approvals SET outcome='running' WHERE id=? AND status='approved' "
                                  "AND queued_until IS NOT NULL AND outcome IS NULL", (aid,))
            self.db.commit()
            return cur.rowcount == 1

    def finish(self, aid, outcome):
        with self.lock:
            self.db.execute("UPDATE approvals SET outcome=?, finished_at=? WHERE id=?",
                            (outcome[:300], int(self.clock()), aid))
            self.db.commit()

    def wait(self, aid, timeout: float, park: dict | None = None) -> str:
        """Blocks for the answer. Returns approved, denied or expired, or queued when `park`
        ({"fingerprint", "hours"}) was given: nobody answered, but the request stays open for later."""
        ev = self.events.get(aid)
        if ev:
            ev.wait(timeout)
        with self.lock:
            row = self.db.execute("SELECT status FROM approvals WHERE id=?", (aid,)).fetchone()
            if row["status"] == "pending":
                if park:
                    self.db.execute("UPDATE approvals SET status='queued', fingerprint=?, queued_until=? "
                                    "WHERE id=? AND status='pending'",
                                    (park["fingerprint"], int(self.clock() + park["hours"] * 3600), aid))
                    self.db.commit()
                    return "queued"
                self.db.execute("UPDATE approvals SET status='expired' WHERE id=? AND status='pending'", (aid,))
                self.db.commit()
                return "expired"
        self.events.pop(aid, None)
        return row["status"]

    def listing(self, person=None, recent=10):
        """Pending and recently decided, for display. The token is a capability to decide, so it is never listed."""
        self.expire_queued()
        cols = "id,person,entry,tool,status,created_at,decided_at,queued_until,outcome"
        who, args = (" AND person=?", [person]) if person else ("", [])
        with self.lock:
            pending = self.db.execute(
                f"SELECT {cols} FROM approvals WHERE status IN ('pending','queued'){who} ORDER BY id", args).fetchall()
            done = self.db.execute(
                f"SELECT {cols} FROM approvals WHERE status NOT IN ('pending','queued'){who} ORDER BY id DESC LIMIT ?",
                [*args, recent]).fetchall()
        return {"pending": [dict(r) for r in pending], "recent": [dict(r) for r in done]}
