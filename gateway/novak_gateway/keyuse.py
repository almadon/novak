"""When each issued key was last used. The registry is mounted read-only, so this lives with the
gateway's own data."""
import time

SCHEMA = "CREATE TABLE IF NOT EXISTS key_use (id TEXT PRIMARY KEY, last_used INTEGER NOT NULL)"
EVERY_S = 60          # a chatty client must not write on every message


class KeyUse:
    def __init__(self, db, lock, clock=time.time):
        self.db, self.lock, self.clock = db, lock, clock
        self._written: dict[str, float] = {}
        with self.lock:
            self.db.execute(SCHEMA)
            self.db.commit()

    def seen(self, key_id: str) -> None:
        now = self.clock()
        if now - self._written.get(key_id, float("-inf")) < EVERY_S:
            return
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO key_use(id,last_used) VALUES(?,?)", (key_id, int(now)))
            self.db.commit()
        self._written[key_id] = now


def read(db) -> dict:
    return {r[0]: r[1] for r in db.execute("SELECT id, last_used FROM key_use")}
