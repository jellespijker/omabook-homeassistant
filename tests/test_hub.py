"""The ssh client against a real ssh server that speaks the hub's protocol."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from custom_components.omabook import hub
from custom_components.omabook.report import BadAnswer, NewerReport, Refused

from .fake_hub import COVER_ID, FakeHub, line, report

PRIVATE, PUBLIC = hub.new_key()


def address(fake: FakeHub) -> hub.Address:
    return hub.Address("127.0.0.1", fake.port, "omabook")


async def ask(fake: FakeHub, **changes: str) -> hub.Answer:
    known = {"host_key": fake.fingerprint(), "host_key_type": "ed25519"}
    return await hub.ask(address(fake), PRIVATE, **(known | changes))


async def closed(fake: FakeHub) -> bool:
    for _ in range(200):
        if not fake.open:
            return True
        await asyncio.sleep(0.01)
    return False


def test_a_new_key() -> None:
    assert PUBLIC.startswith("ssh-ed25519 ") and len(PUBLIC.split()) == 2
    assert "OPENSSH PRIVATE KEY" in PRIVATE
    assert hub.new_key()[1] != PUBLIC
    assert hub.fingerprints_in(hub.fingerprint(PUBLIC)) == {hub.fingerprint(PUBLIC)}


@pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="needs ssh-keygen")
def test_keys_as_openssh_reads_them(tmp_path: Path) -> None:
    file = tmp_path / "key.pub"
    file.write_text(PUBLIC + "\n")
    shown = subprocess.run(
        ["ssh-keygen", "-lf", file], capture_output=True, text=True, check=True
    ).stdout
    assert shown.split()[1] == hub.fingerprint(PUBLIC)


def test_fingerprints_in_what_the_hub_prints() -> None:
    one, two = "SHA256:" + "a+/9" * 10 + "abc", "SHA256:" + "B" * 43
    printed = f"Its key: x\n  ssh-ed25519 {one}\n  ssh-rsa {two}\n"
    assert hub.fingerprints_in(printed) == {one, two}
    for bad in ("", "SHA256:short", one + "d", "MD5:aa:bb", "yes"):
        assert hub.fingerprints_in(bad) == set()


async def test_asks_with_an_empty_line(fake_hub: FakeHub) -> None:
    answer = await ask(fake_hub)
    assert answer.report.reading.current.title == "Middlemarch"
    assert (answer.host_key, answer.host_key_type) == (
        fake_hub.fingerprint(),
        "ed25519",
    )
    assert fake_hub.asked == [("omabook hub observe", b"\n")]
    assert fake_hub.logins == ["omabook"]
    assert set(fake_hub.offered) == {PUBLIC}
    assert await closed(fake_hub)


async def test_says_which_cover_it_has(fake_hub: FakeHub) -> None:
    answer = await hub.ask(
        address(fake_hub), PRIVATE, fake_hub.fingerprint(), "ed25519", COVER_ID
    )
    assert fake_hub.asked[0][1] == f"{COVER_ID}\n".encode()
    assert answer.report.reading.current.cover.data is None


async def test_the_largest_report_the_hub_makes(fake_hub: FakeHub) -> None:
    answer = report()
    answer["reading"]["current"]["cover"]["data"] = "/9j/" + "A" * (64 * 1024 - 4)
    answer["failures"] = answer["failures"] * 10
    fake_hub.report = answer
    read = (await ask(fake_hub)).report
    assert len(read.reading.current.cover.data) == 48 * 1024


async def test_wrong_host_key(fake_hub: FakeHub) -> None:
    with pytest.raises(hub.HostKeyMismatch):
        await ask(fake_hub, host_key="SHA256:" + "A" * 43)
    # Refused before this side's key or anything else was sent.
    assert fake_hub.offered == [] and fake_hub.asked == [] and fake_hub.logins == []
    assert await closed(fake_hub)


async def test_a_hub_that_changed_its_kind_of_key(make_hub) -> None:
    fake = await make_hub("ecdsa-sha2-nistp256")
    with pytest.raises(hub.HostKeyMismatch):
        await ask(fake, host_key="SHA256:" + "A" * 43, host_key_type="ed25519")
    assert fake.offered == []


@pytest.mark.parametrize(
    ("index", "kind"), [(0, "ed25519"), (1, "ecdsa"), (2, "rsa")]
)
async def test_pins_whichever_host_key_was_pasted(
    make_hub, index: int, kind: str
) -> None:
    fake = await make_hub("ssh-ed25519", "ecdsa-sha2-nistp256", "ssh-rsa")
    answer = await hub.pin_and_ask(address(fake), PRIVATE, {fake.fingerprint(index)})
    assert (answer.host_key, answer.host_key_type) == (fake.fingerprint(index), kind)
    # Asked once, over the one connection whose key matched.
    assert len(fake.asked) == 1
    again = await hub.ask(address(fake), PRIVATE, answer.host_key, kind)
    assert again.host_key == answer.host_key
    assert await closed(fake)


@pytest.mark.parametrize("kind", ["ecdsa-sha2-nistp384", "ssh-rsa"])
async def test_pins_a_hub_without_an_ed25519_key(make_hub, kind: str) -> None:
    fake = await make_hub(kind)
    answer = await hub.pin_and_ask(address(fake), PRIVATE, {fake.fingerprint()})
    assert answer.host_key == fake.fingerprint()


async def test_a_server_that_resets_on_a_kind_it_lacks(
    make_hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As OpenSSH's sshd does when it has no host key of the kind asked for."""
    fake = await make_hub("ssh-rsa")
    ask_once = hub._ask_once

    async def reset(address, key, pins, types, cover_id):
        if list(types) != ["rsa"]:
            raise hub.CannotConnect("reset") from ConnectionResetError()
        return await ask_once(address, key, pins, types, cover_id)

    monkeypatch.setattr(hub, "_ask_once", reset)
    answer = await hub.pin_and_ask(address(fake), PRIVATE, {fake.fingerprint()})
    assert answer.host_key_type == "rsa"


async def test_pins_nothing_that_wasnt_pasted(make_hub) -> None:
    fake = await make_hub("ssh-ed25519", "ssh-rsa")
    with pytest.raises(hub.HostKeyMismatch):
        await hub.pin_and_ask(address(fake), PRIVATE, {"SHA256:" + "A" * 43})
    assert fake.offered == [] and fake.asked == []


async def test_refused_key(fake_hub: FakeHub) -> None:
    fake_hub.observers = set()
    with pytest.raises(hub.KeyRefused):
        await ask(fake_hub)
    with pytest.raises(hub.KeyRefused):
        await hub.pin_and_ask(address(fake_hub), PRIVATE, {fake_hub.fingerprint()})
    assert fake_hub.asked == []
    assert await closed(fake_hub)


async def test_busy(fake_hub: FakeHub) -> None:
    fake_hub.mode = "busy"
    with pytest.raises(Refused) as refused:
        await ask(fake_hub)
    assert refused.value.code == "busy"
    assert await closed(fake_hub)


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"This hub runs Omabook's hub session and nothing else.\n",
        b'{"report":1,"hub":{"daemon":"runn',
        b"\x00\xff\n",
    ],
)
async def test_malformed_answer(fake_hub: FakeHub, raw: bytes) -> None:
    fake_hub.raw = raw
    with pytest.raises(BadAnswer):
        await ask(fake_hub)
    assert await closed(fake_hub)


@pytest.mark.parametrize("newline", [b"", b"\n"])
async def test_oversized_answer(fake_hub: FakeHub, newline: bytes) -> None:
    fake_hub.raw = b"x" * (4 * 1024 * 1024) + newline
    with pytest.raises(BadAnswer, match="too large"):
        await ask(fake_hub)
    assert await closed(fake_hub)


async def test_only_the_first_line_counts(fake_hub: FakeHub) -> None:
    fake_hub.raw = line(report()) + b"something after\n"
    assert (await ask(fake_hub)).report.daemon == "running"


async def test_a_newer_report(fake_hub: FakeHub) -> None:
    fake_hub.report["report"] = 7
    with pytest.raises(NewerReport):
        await ask(fake_hub)


async def test_a_hub_that_never_answers(
    fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(hub, "ASK_TIMEOUT", 0.5)
    fake_hub.mode = "hang"
    with pytest.raises(hub.CannotConnect):
        await ask(fake_hub)
    assert await closed(fake_hub)


async def test_a_cancelled_ask_closes_its_connection(fake_hub: FakeHub) -> None:
    fake_hub.mode = "hang"
    task = asyncio.create_task(ask(fake_hub))
    while not fake_hub.asked:
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await closed(fake_hub)


async def test_nothing_there(fake_hub: FakeHub) -> None:
    await hub.check_server("127.0.0.1", fake_hub.port)
    assert fake_hub.logins == []
    await fake_hub.stop()
    for attempt in (
        ask(fake_hub),
        hub.pin_and_ask(address(fake_hub), PRIVATE, {fake_hub.fingerprint()}),
        hub.check_server("127.0.0.1", fake_hub.port),
    ):
        with pytest.raises(hub.CannotConnect):
            await attempt


async def test_something_else_than_ssh(socket_enabled: None) -> None:
    async def greet(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
        writer.close()

    server = await asyncio.start_server(greet, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        with pytest.raises(hub.CannotConnect):
            await hub.check_server("127.0.0.1", port)
    finally:
        server.close()
        await server.wait_closed()


async def test_nothing_of_this_computers_ssh_is_used(
    fake_hub: FakeHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A known_hosts that trusts the server, and a config, change nothing."""
    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    public = fake_hub.host_keys[0].export_public_key().decode()
    (ssh / "known_hosts").write_text(f"[127.0.0.1]:{fake_hub.port} {public}")
    (ssh / "config").write_text("Host *\n  User someone-else\n  Port 1\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SSH_AUTH_SOCK", str(tmp_path / "agent"))
    with pytest.raises(hub.HostKeyMismatch):
        await ask(fake_hub, host_key="SHA256:" + "A" * 43)
    await ask(fake_hub)
    assert fake_hub.logins == ["omabook"]


_opened: list[str] | None = None


def _watch(event: str, args: tuple) -> None:
    if _opened is None or event != "open" or not isinstance(args[0], str | bytes):
        return
    _opened.append(os.fsdecode(args[0]))


# An audit hook can't be removed again: one, which watches only when asked to.
sys.addaudithook(_watch)


async def test_no_ssh_file_of_this_computer_is_opened(
    fake_hub: FakeHub, scratch_home: Path
) -> None:
    global _opened
    ssh = scratch_home / ".ssh"
    ssh.mkdir()
    for name in ("config", "known_hosts", "id_ed25519", "id_rsa", "id_ed25519.pub"):
        (ssh / name).write_text("")
    _opened = []
    try:
        await hub.check_server("127.0.0.1", fake_hub.port)
        await hub.pin_and_ask(address(fake_hub), PRIVATE, {fake_hub.fingerprint()})
        await ask(fake_hub)
        assert [path for path in _opened if str(ssh) in path] == []
    finally:
        _opened = None


async def test_checking_for_a_server_offers_nothing(fake_hub: FakeHub) -> None:
    await hub.check_server("127.0.0.1", fake_hub.port)
    assert fake_hub.logins == [] and fake_hub.offered == [] and fake_hub.asked == []
    assert await closed(fake_hub)
