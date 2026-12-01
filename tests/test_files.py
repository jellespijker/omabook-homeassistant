"""The files Home Assistant and HACS read."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from custom_components.omabook import config_flow, hub
from custom_components.omabook.binary_sensor import BackupProblem, BackupsSetUp
from custom_components.omabook.const import DOMAIN
from custom_components.omabook.sensor import SENSORS

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / DOMAIN


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def flatten(tree: dict, prefix: str = "") -> dict[str, str]:
    flat = {}
    for key, value in tree.items():
        if isinstance(value, dict):
            flat |= flatten(value, f"{prefix}{key}.")
        else:
            flat[prefix + key] = value
    return flat


ENGLISH = flatten(load(COMPONENT / "translations" / "en.json"))


@pytest.mark.parametrize(
    "language", sorted(p.stem for p in (COMPONENT / "translations").glob("*.json"))
)
def test_translations_match(language: str) -> None:
    other = flatten(load(COMPONENT / "translations" / f"{language}.json"))
    assert other.keys() == ENGLISH.keys()
    for key, text in other.items():
        assert text.strip(), key
        assert sorted(re.findall(r"{\w+}", text)) == sorted(
            re.findall(r"{\w+}", ENGLISH[key])
        ), key


def test_english_and_dutch() -> None:
    assert (COMPONENT / "translations" / "nl.json").is_file()


def test_every_entity_and_error_has_its_words() -> None:
    for description in SENSORS:
        assert f"entity.sensor.{description.key}.name" in ENGLISH
        for option in description.options or ():
            assert f"entity.sensor.{description.key}.state.{option}" in ENGLISH
    for key in ("backup_problem", "backups_set_up"):
        assert f"entity.binary_sensor.{key}.name" in ENGLISH
    assert BackupProblem and BackupsSetUp
    source = (COMPONENT / "config_flow.py").read_text()
    used = set(re.findall(r'(?:errors\[[\w"]+\] = |"base": |CONF_\w+: )"(\w+)"', source))
    used |= set(config_flow._REFUSALS.values())
    for error in used:
        assert f"config.error.{error}" in ENGLISH, error


def test_manifest_and_hacs() -> None:
    manifest = load(COMPONENT / "manifest.json")
    keys = list(manifest)
    assert keys == ["domain", "name", *sorted(keys[2:])]
    assert manifest["domain"] == DOMAIN
    changelog = (ROOT / "CHANGELOG.md").read_text()
    assert f"## {manifest['version']}" in changelog
    [requirement] = manifest["requirements"]
    assert requirement.startswith("asyncssh")
    assert requirement in (ROOT / "requirements_test.txt").read_text()
    assert load(ROOT / "hacs.json")["name"] == "Omabook"
    assert (COMPONENT / "brand" / "icon.png").read_bytes().startswith(b"\x89PNG")


def test_the_command_in_the_texts_is_the_hubs() -> None:
    assert hub.COMMAND == "omabook hub observe"
    for key, text in ENGLISH.items():
        if "observer add \"{public_key}\"" in text:
            assert "--library" in text, key
