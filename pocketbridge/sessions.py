import asyncio
import secrets
import sqlite3
import time
from collections import deque
from contextlib import closing
from dataclasses import dataclass, field
from hashlib import sha256
from math import ceil
from pathlib import Path

from starlette.websockets import WebSocket

CODE_LIFETIME = 600
SESSION_LIFETIME = 12 * 60 * 60
REMEMBERED_LIFETIME = 365 * 24 * 60 * 60
REVOKED = 4001


def device_name(user_agent: str) -> str:
    for marker, name in (
        ("iPad", "iPad"), ("iPhone", "iPhone"), ("Android", "Android device"),
        ("Windows", "Windows device"), ("Macintosh", "Mac"), ("Linux", "Linux device"),
    ):
        if marker in user_agent:
            return name
    return "Web browser"


@dataclass(frozen=True)
class Device:
    id: str
    name: str
    address: str
    online: bool


@dataclass
class Session:
    id: str
    name: str
    address: str
    expires: float
    sockets: set[WebSocket] = field(default_factory=set)


class PairingLimits:
    window = 60
    per_address = 5
    total = 30

    def __init__(self):
        self.attempts: deque[tuple[float, str]] = deque()

    def attempt(self, address: str, now: float) -> int:
        while self.attempts and self.attempts[0][0] <= now - self.window:
            self.attempts.popleft()
        local = [when for when, peer in self.attempts if peer == address]
        if len(local) >= self.per_address:
            return ceil(local[0] + self.window - now)
        if len(self.attempts) >= self.total:
            return ceil(self.attempts[0][0] + self.window - now)
        self.attempts.append((now, address))
        return 0


class Sessions:
    """Mutations run on the ASGI loop. The desktop reads immutable snapshots."""

    max_devices = 16
    max_tabs = 4

    def __init__(self, *, control: bool = False, database: Path | None = None):
        self.sessions: dict[str, Session] = {}
        self.devices: tuple[Device, ...] = ()
        self.limits = PairingLimits()
        self.control = control
        self.database = database
        self.lifetime = REMEMBERED_LIFETIME if database is not None else SESSION_LIFETIME
        self.code = ""
        self.code_expires = 0.0
        if database is not None:
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS paired_devices (
                    token_hash TEXT PRIMARY KEY, id TEXT NOT NULL, name TEXT NOT NULL,
                    address TEXT NOT NULL, expires REAL NOT NULL
                )""")
                db.execute("DELETE FROM paired_devices WHERE expires <= ?", (time.time(),))
                for key, *fields in db.execute("SELECT token_hash, id, name, address, expires FROM paired_devices"):
                    self.sessions[key] = Session(*fields)
            self.publish()
        self.rotate_code()

    def rotate_code(self) -> None:
        code = self.code
        while code == self.code:
            code = f"{secrets.randbelow(1_000_000):06d}"
        self.code = code
        self.code_expires = time.monotonic() + CODE_LIFETIME

    def valid_code(self, code: str) -> bool:
        if time.monotonic() >= self.code_expires:
            self.rotate_code()
        return secrets.compare_digest(code, self.code)

    def get(self, token: str | None) -> Session | None:
        session = self.sessions.get(sha256(token.encode()).hexdigest()) if token else None
        return session if session and session.expires > time.time() else None

    def create(self, address: str, user_agent: str) -> str:
        token = secrets.token_urlsafe(32)
        key = sha256(token.encode()).hexdigest()
        session = Session(
            secrets.token_hex(8), device_name(user_agent), address, time.time() + self.lifetime,
        )
        if self.database is not None:
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("INSERT INTO paired_devices VALUES (?, ?, ?, ?, ?)",
                           (key, session.id, session.name, session.address, session.expires))
        self.sessions[key] = session
        self.publish()
        return token

    def publish(self) -> None:
        self.devices = tuple(
            Device(session.id, session.name, session.address, bool(session.sockets))
            for session in self.sessions.values()
        )

    async def grant_control(self, enabled: bool) -> None:
        self.control = enabled
        sockets = [ws for session in self.sessions.values() for ws in session.sockets]
        await asyncio.gather(*(ws.send_json({"type": "control", "enabled": enabled}) for ws in sockets),
                             return_exceptions=True)

    async def revoke(self, token: str) -> None:
        await self._revoke(sha256(token.encode()).hexdigest())

    async def _revoke(self, key: str) -> None:
        session = self.sessions.get(key)
        if session:
            if self.database is not None:
                with closing(sqlite3.connect(self.database)) as db, db:
                    db.execute("DELETE FROM paired_devices WHERE token_hash = ?", (key,))
            del self.sessions[key]
            self.publish()
            await asyncio.gather(
                *(socket.close(code=REVOKED) for socket in tuple(session.sockets)), return_exceptions=True,
            )

    async def disconnect(self, device_id: str) -> None:
        key = next((key for key, session in self.sessions.items() if session.id == device_id), None)
        if key:
            await self._revoke(key)

    async def maintain(self) -> None:
        while True:
            if time.monotonic() >= self.code_expires:
                self.rotate_code()
            now = time.time()
            for key in [key for key, session in self.sessions.items() if session.expires <= now]:
                await self._revoke(key)
            await asyncio.sleep(1)
