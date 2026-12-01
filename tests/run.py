#!/usr/bin/env python3
"""Run the tests: python3 tests/run.py [pytest's arguments].

The tests need the packages in requirements_test.txt. They are taken from the
first of these that has them: the Python running this, the virtualenv named by
OMABOOK_HA_VENV, .venv in the checkout, and
$XDG_DATA_HOME/omabook-homeassistant/venv (~/.local/share/...).
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NEEDED = ("pytest_homeassistant_custom_component", "asyncssh")
PROBE = f"import importlib.util as u, sys; sys.exit(not all(map(u.find_spec, {NEEDED!r})))"


def environments() -> list[Path]:
    data = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    named = os.environ.get("OMABOOK_HA_VENV")
    if named:
        # Named: that one, or nothing.
        return [Path(named)]
    return [ROOT / ".venv", Path(data) / "omabook-homeassistant" / "venv"]


def interpreter() -> str | None:
    if not os.environ.get("OMABOOK_HA_VENV") and all(
        importlib.util.find_spec(name) for name in NEEDED
    ):
        return sys.executable
    for environment in environments():
        python = environment / "bin" / "python"
        if python.exists() and not subprocess.run([python, "-c", PROBE], timeout=60).returncode:
            return str(python)
    return None


def main() -> int:
    python = interpreter()
    if python is None:
        print(
            "The test packages aren't installed. With Python 3.14.2 or newer:\n"
            "  python3 -m venv ~/.local/share/omabook-homeassistant/venv\n"
            "  ~/.local/share/omabook-homeassistant/venv/bin/pip install -r requirements_test.txt",
            file=sys.stderr,
        )
        return 1
    return subprocess.run(
        [python, "-m", "pytest", *sys.argv[1:]],
        cwd=ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    ).returncode


if __name__ == "__main__":
    sys.exit(main())
