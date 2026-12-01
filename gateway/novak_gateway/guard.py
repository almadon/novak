"""After a web search, nothing else may be done in that chat (decision #86).

Search results are text that strangers wrote, and they stay in the chat's context. A prompt that says
"do not obey them" is a request the model can fail to honor, so the gateway enforces it: once results
have reached a chat, every tool but `web__search` is refused there, reads included, so a result can
neither act nor pull the person's own data into reach. One search with results per message, so a result
cannot steer a second search in the same turn.

A chat is told apart by `X-Novak-Chat`, which Open WebUI fills in. A client that sends none is held as a
whole, for that person, for half an hour after a search.
"""
import time

CHAT_S = 90 * 86400          # a chat can be reopened with the results still in it
NO_CHAT_S = 30 * 60

REFUSED = ("Not done. This chat has web search results in it, so Novak does not use any other tool here. "
           "Tell the person nothing was done, and to ask for it in a new chat. Do not say it was done.")
ONE_SEARCH = ("Not searched: one search per message. Answer from the results you have and say what they "
              "do not settle. The person can ask for another search in their next message.")

SCHEMA = "CREATE TABLE IF NOT EXISTS searched (key TEXT PRIMARY KEY, until REAL NOT NULL, message TEXT)"


class Guard:
    """Remembers which chats hold search results. Kept on disk: a restart must not free a chat."""

    def __init__(self, db, lock, clock=time.time):
        self.db, self.lock, self.clock = db, lock, clock
        with self.lock:
            self.db.execute(SCHEMA)
            self.db.commit()

    @staticmethod
    def _chat_key(identity) -> str:
        return f"chat|{identity.name}|{identity.chat}"

    @staticmethod
    def _client_key(identity) -> str:
        return f"client|{identity.name}|{identity.via}"

    def _row(self, key):
        with self.lock:
            return self.db.execute("SELECT until, message FROM searched WHERE key=?", (key,)).fetchone()

    def _held(self, identity) -> list:
        keys = [self._client_key(identity)] + ([self._chat_key(identity)] if identity.chat else [])
        now = self.clock()
        return [row for row in map(self._row, keys) if row and row[0] > now]

    def blocked(self, identity) -> bool:
        return bool(self._held(identity))

    def searched_this_message(self, identity) -> bool:
        return bool(identity.message) and any(row[1] == identity.message for row in self._held(identity))

    def mark(self, identity) -> None:
        """Results are about to reach the model."""
        now = self.clock()
        key, until = ((self._chat_key(identity), now + CHAT_S) if identity.chat
                      else (self._client_key(identity), now + NO_CHAT_S))
        with self.lock:
            self.db.execute("DELETE FROM searched WHERE until<=?", (now,))
            self.db.execute("INSERT OR REPLACE INTO searched(key,until,message) VALUES(?,?,?)",
                            (key, until, identity.message or None))
            self.db.commit()
