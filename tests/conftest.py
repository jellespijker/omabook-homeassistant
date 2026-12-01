"""Shared fixtures. Every hub here is a fake one on this computer."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import pytest

from .fake_hub import FakeHub


@pytest.fixture(autouse=True)
def scratch_home(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """No test sees the real home: its ssh files stay unread."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("SSH_AUTH_SOCK", raising=False)
    return home


@pytest.fixture
async def make_hub(
    socket_enabled: None,
) -> AsyncIterator[Callable[..., Awaitable[FakeHub]]]:
    hubs: list[FakeHub] = []

    async def make(*host_keys: str) -> FakeHub:
        hub = FakeHub(tuple(host_keys) or ("ssh-ed25519",))
        await hub.start()
        hubs.append(hub)
        return hub

    yield make
    for hub in hubs:
        await hub.stop()


@pytest.fixture
async def fake_hub(make_hub: Callable[..., Awaitable[FakeHub]]) -> FakeHub:
    return await make_hub()


@pytest.fixture
def ha(enable_custom_integrations: None, socket_enabled: None) -> None:
    """For the tests that run inside Home Assistant."""
