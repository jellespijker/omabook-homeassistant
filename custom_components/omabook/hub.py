"""Asking a hub for its report over ssh, as an observer.

One connection for each ask, closed with the answer. The hub's host key is
pinned by its SHA256 fingerprint: a server showing any other is refused during
the key exchange, before this side's key is offered. No ssh configuration,
known_hosts file, agent, password or other key of this computer is used.

Nothing here depends on Home Assistant.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Collection, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

import asyncssh

from .const import DEFAULT_USERNAME
from .report import BadAnswer, Report, parse

COMMAND = "omabook hub observe"

CONNECT_TIMEOUT = 15.0
LOGIN_TIMEOUT = 20.0
# The hub stops the command after 60 seconds; its container closes the
# connection after 90.
ASK_TIMEOUT = 75.0
CLOSE_TIMEOUT = 5.0
# A report is a few kilobytes, plus a cover of at most 48 KiB in Base64.
MAX_ANSWER = 256 * 1024

# The kinds of host key a hub may show, the preferred one first, and the ssh
# algorithms that go with each. No certificates, and no SHA-1.
HOST_KEY_TYPES: dict[str, tuple[str, ...]] = {
    "ed25519": ("ssh-ed25519",),
    "ecdsa": ("ecdsa-sha2-nistp256", "ecdsa-sha2-nistp384", "ecdsa-sha2-nistp521"),
    "rsa": ("rsa-sha2-512", "rsa-sha2-256"),
}

_FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}(?![A-Za-z0-9+/])")


class HubError(Exception):
    """The hub gave no answer."""


class CannotConnect(HubError):
    """The hub couldn't be reached, or the connection failed."""


class HostKeyMismatch(HubError):
    """The server's host key is not the pinned one."""


class KeyRefused(HubError):
    """The server didn't take this side's key."""


@dataclass(frozen=True)
class Address:
    host: str
    port: int
    username: str


@dataclass(frozen=True)
class Answer:
    report: Report
    # The host key the server showed.
    host_key: str
    host_key_type: str


def new_key() -> tuple[str, str]:
    """A new ed25519 key: its private half, and the public line for the hub."""
    key = asyncssh.generate_private_key("ssh-ed25519")
    private = key.export_private_key("openssh").decode("ascii")
    kind, blob = key.export_public_key("openssh").decode("ascii").split()[:2]
    return private, f"{kind} {blob}"


def fingerprint(public_line: str) -> str:
    """The SHA256 fingerprint of a public key line, as ssh-keygen -l shows it."""
    return asyncssh.import_public_key(public_line).get_fingerprint()


def fingerprints_in(text: str) -> set[str]:
    """Every SHA256 fingerprint in what was pasted."""
    return set(_FINGERPRINT.findall(text))


async def check_server(host: str, port: int) -> None:
    """Whether an ssh server answers there. Logs in as no one."""
    # Not asyncssh.get_server_host_key, which reads this computer's own keys.
    # No key is trusted and none offered: the connection ends at the host key.
    client = _Pinned(())
    address = Address(host, port, DEFAULT_USERNAME)
    try:
        async with asyncio.timeout(CONNECT_TIMEOUT):
            async with _connection(address, None, client, _algorithms(HOST_KEY_TYPES)):
                pass
    except (OSError, TimeoutError, asyncssh.Error) as err:
        if client.presented is None:
            raise CannotConnect(
                f"no ssh server answered: {type(err).__name__}"
            ) from err


def _algorithms(types: Collection[str]) -> list[str]:
    return [alg for kind in types for alg in HOST_KEY_TYPES[kind]]


class _Pinned(asyncssh.SSHClient):
    """Accepts a host key only by a pinned fingerprint."""

    def __init__(self, pins: Collection[str]) -> None:
        self.pins = pins
        self.presented: str | None = None
        self.kind: str | None = None

    def validate_host_public_key(
        self, host: str, addr: str, port: int, key: asyncssh.SSHKey
    ) -> bool:
        self.presented = key.get_fingerprint()
        algorithm = key.get_algorithm()
        self.kind = next((kind for kind in HOST_KEY_TYPES if kind in algorithm), None)
        return self.presented in self.pins


@asynccontextmanager
async def _connection(
    address: Address,
    key: asyncssh.SSHKey | None,
    client: _Pinned,
    algorithms: Sequence[str],
) -> AsyncIterator[asyncssh.SSHClientConnection]:
    connection = await asyncssh.connect(
        address.host,
        address.port,
        username=address.username,
        client_factory=lambda: client,
        # Only this key: None keeps asyncssh from loading the computer's own.
        client_keys=None if key is None else [key],
        # Nothing is trusted but what the client factory accepts.
        known_hosts=([], [], []),
        server_host_key_algs=list(algorithms),
        x509_trusted_certs=None,
        config=None,
        agent_path=None,
        agent_forwarding=False,
        pkcs11_provider=None,
        gss_host=None,
        preferred_auth="publickey",
        password_auth=False,
        kbdint_auth=False,
        host_based_auth=False,
        # An answer is small; compression would only let it grow unseen.
        compression_algs=None,
        connect_timeout=CONNECT_TIMEOUT,
        login_timeout=LOGIN_TIMEOUT,
    )
    try:
        yield connection
    finally:
        # A connection left open holds one of the observer's two places.
        try:
            connection.close()
            async with asyncio.timeout(CLOSE_TIMEOUT):
                await connection.wait_closed()
        except (TimeoutError, OSError, asyncssh.Error):
            pass
        finally:
            connection.abort()


async def _read_line(connection: asyncssh.SSHClientConnection, said: str) -> bytes:
    process = await connection.create_process(
        COMMAND, encoding=None, stderr=asyncssh.DEVNULL
    )
    try:
        process.stdin.write(f"{said}\n".encode("ascii"))
        process.stdin.write_eof()
    except (OSError, asyncssh.Error):
        # A hub that is busy answers and closes without reading.
        pass
    answer = bytearray()
    while b"\n" not in answer:
        piece = await process.stdout.read(16 * 1024)
        if not piece:
            break
        answer += piece
        if len(answer) > MAX_ANSWER:
            raise BadAnswer("the answer is too large")
    if not answer:
        raise BadAnswer("the hub answered nothing")
    return bytes(answer).split(b"\n", 1)[0]


async def _ask_once(
    address: Address,
    key: asyncssh.SSHKey,
    pins: Collection[str],
    types: Sequence[str],
    cover_id: str,
) -> Answer:
    client = _Pinned(pins)
    try:
        async with _connection(address, key, client, _algorithms(types)) as connection:
            line = await _read_line(connection, cover_id)
    except asyncssh.HostKeyNotVerifiable as err:
        raise HostKeyMismatch("the hub's host key is not the pinned one") from err
    except asyncssh.PermissionDenied as err:
        raise KeyRefused("the hub didn't take the key") from err
    except (OSError, TimeoutError, asyncssh.Error) as err:
        raise CannotConnect(f"the connection failed: {type(err).__name__}") from err
    presented, kind = client.presented, client.kind
    # Never with an empty trust list, which leaves every key to the client above.
    if presented is None or presented not in pins or kind is None:
        raise HostKeyMismatch("the hub's host key was not checked")
    return Answer(parse(line), presented, kind)


async def ask(
    address: Address,
    private_key: str,
    host_key: str,
    host_key_type: str,
    cover_id: str = "",
) -> Answer:
    """Ask the pinned hub for its report, saying which cover is had already.

    Raises HubError, or what report.parse raises.
    """
    # The pinned kind first, so that a hub with several keys shows that one; the
    # others after it, so that a hub that dropped it is seen to have changed.
    types = sorted(HOST_KEY_TYPES, key=lambda kind: kind != host_key_type)
    key = asyncssh.import_private_key(private_key)
    try:
        async with asyncio.timeout(ASK_TIMEOUT):
            return await _ask_once(address, key, {host_key}, types, cover_id)
    except TimeoutError as err:
        raise CannotConnect("the hub took too long") from err


async def pin_and_ask(
    address: Address, private_key: str, expected: Collection[str]
) -> Answer:
    """Find which of the hub's host keys has an expected fingerprint, and ask.

    A server picks which of its keys to show by what the client accepts, so
    each kind is tried by itself until one matches.
    """
    key = asyncssh.import_private_key(private_key)
    mismatch: HostKeyMismatch | None = None
    failed: CannotConnect | None = None
    try:
        async with asyncio.timeout(ASK_TIMEOUT):
            for kind in HOST_KEY_TYPES:
                try:
                    return await _ask_once(address, key, set(expected), [kind], "")
                except HostKeyMismatch as err:
                    mismatch = err
                except CannotConnect as err:
                    # A server without a key of this kind ends the connection
                    # one way or another: only silence ends the search.
                    if isinstance(err.__cause__, TimeoutError):
                        raise
                    failed = err
    except TimeoutError as err:
        raise CannotConnect("the hub took too long") from err
    if mismatch is not None:
        raise mismatch
    raise failed or CannotConnect("the connection failed")
