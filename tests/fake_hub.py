"""An ssh server that speaks the hub's observer protocol, in this process.

As the released hub does it (docs/hub-report.md): a key that is an observer's
runs one forced command, which takes one line on its input and answers one line
of JSON.
"""

from __future__ import annotations

import asyncio
import copy
import json
import re
from typing import Any

import asyncssh

COVER_ID = "9f2c" * 16
PICTURE = b"\xff\xd8\xff\xe0" + b"not really a picture" * 4

# The example of the hub's own documentation, with a cover that can be read.
REPORT: dict[str, Any] = {
    "report": 1,
    "generated": "2026-11-30T19:00:00Z",
    "hub": {"version": "0.10.0", "daemon": "running"},
    "work": {
        "state": "running",
        "kind": "graph",
        "done": 2,
        "total": 7,
        "waiting": 3,
        "title": "Dune",
    },
    "failures": [
        {
            "kind": "graph",
            "code": "AiTimedOut",
            "at": "2026-11-29T08:12:00Z",
            "title": "Emma",
        }
    ],
    "backups": {
        "set_up": True,
        "last_snapshot": "2026-11-30T02:00:00Z",
        "warnings": [{"kind": "disk-absent", "medium": "disk"}],
    },
    "reading": {
        "available": True,
        "date": "2026-11-30",
        "current": {
            "percent": 42.5,
            "last_read": "2026-11-30T18:41:00Z",
            "title": "Middlemarch",
            "cover": {
                "id": COVER_ID,
                "type": "image/jpeg",
                "data": "/9j/4G5vdCByZWFsbHkgYSBwaWN0dXJlbm90IHJlYWxseSBhIHBpY3R1cmVub3QgcmVhbGx5IGEgcGljdHVyZW5vdCByZWFsbHkgYSBwaWN0dXJl",
            },
        },
        "books_being_read": 2,
        "today_seconds": 1500,
        "year_seconds": 86400,
        "streak_days": 3,
        "longest_streak_days": 12,
        "finished_this_year": 14,
        "goal": {"kind": "books", "target": 24, "done": 14},
    },
}
TITLES = ("Dune", "Emma", "Middlemarch")


def report() -> dict[str, Any]:
    return copy.deepcopy(REPORT)


def line(answer: Any) -> bytes:
    return json.dumps(answer, separators=(",", ":")).encode() + b"\n"


def refusal(code: str, retry_after: int | None = None) -> bytes:
    error: dict[str, Any] = {"code": code}
    if retry_after:
        error["retry_after"] = retry_after
    return line({"report": 1, "error": error})


class FakeHub:
    def __init__(self, host_keys: tuple[str, ...] = ("ssh-ed25519",)) -> None:
        self.host_keys = [asyncssh.generate_private_key(kind) for kind in host_keys]
        # The public keys that are taken; None takes any.
        self.observers: set[str] | None = None
        self.report = report()
        # Sent instead of the report, when set.
        self.raw: bytes | None = None
        # "busy": answer without reading. "hang": never answer.
        self.mode = ""
        self.port = 0
        self.logins: list[str] = []
        self.offered: list[str] = []
        self.asked: list[tuple[str | None, bytes]] = []
        self.open = 0
        self._server: asyncssh.SSHAcceptor | None = None
        self._connections: set[asyncssh.SSHServerConnection] = set()

    def fingerprint(self, index: int = 0) -> str:
        return self.host_keys[index].get_fingerprint()

    async def start(self, port: int = 0) -> None:
        hub = self

        class Server(asyncssh.SSHServer):
            def connection_made(self, conn: asyncssh.SSHServerConnection) -> None:
                hub.open += 1
                hub._connections.add(conn)
                self._conn = conn

            def connection_lost(self, exc: Exception | None) -> None:
                hub.open -= 1
                hub._connections.discard(self._conn)

            def begin_auth(self, username: str) -> bool:
                hub.logins.append(username)
                return True

            def public_key_auth_supported(self) -> bool:
                return True

            def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
                public = " ".join(key.export_public_key().decode().split()[:2])
                hub.offered.append(public)
                return hub.observers is None or public in hub.observers

        self._server = await asyncssh.create_server(
            Server,
            "127.0.0.1",
            port,
            server_host_keys=self.host_keys,
            process_factory=self._observe,
            encoding=None,
        )
        self.port = self._server.get_port()

    async def _observe(self, process: asyncssh.SSHServerProcess) -> None:
        if self.mode == "busy":
            self.asked.append((process.command, b""))
            process.stdout.write(refusal("busy"))
            process.exit(1)
            return
        try:
            async with asyncio.timeout(5):
                said = await process.stdin.readline()
        except TimeoutError:
            process.stdout.write(refusal("bad-input"))
            process.exit(1)
            return
        self.asked.append((process.command, said))
        if self.mode == "hang":
            await process.wait_closed()
            return
        if self.raw is not None:
            process.stdout.write(self.raw)
            process.exit(0)
            return
        if not re.fullmatch(rb"([0-9a-f]{64})?\n?", said):
            process.stdout.write(refusal("bad-input"))
            process.exit(1)
            return
        answer = copy.deepcopy(self.report)
        cover = ((answer.get("reading") or {}).get("current") or {}).get("cover")
        if cover and cover["id"] == said.strip().decode():
            cover.pop("data", None)
        process.stdout.write(line(answer))
        process.exit(0)

    async def stop(self) -> None:
        if self._server is None:
            return
        self._server.close()
        for conn in list(self._connections):
            conn.abort()
        await self._server.wait_closed()
        self._server = None
        for _ in range(100):
            if not self.open:
                break
            await asyncio.sleep(0.01)
