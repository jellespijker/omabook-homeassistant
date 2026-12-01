# AGENTS.md

A Home Assistant custom integration, installed through HACS, that shows an Omabook hub's health and
the owner's reading. Read [README.md](README.md) for what it does.

## The contract

Omabook defines the protocol, in its repository: `docs/hub-report.md` (the report, version 1, how to
ask, the limits) and ADR 0019. Read them at the released tag, not at a branch. A change here follows
that contract; a change to the contract is made in Omabook first.

## Rules

- Read-only and hub-only: one report, no control, no Assist features, one reader per hub. Anything
  that changes something on a hub needs a new decision in Omabook (ADR 0019).
- A host key that isn't the pinned one is refused before anything is sent, and only a person changes
  the pin.
- The private key never reaches logs, diagnostics, attributes or error messages. Titles and covers
  never reach diagnostics, logs or error messages. Diagnostics are a list of allowed fields.
- What the hub sends is checked field by field (`report.py`): unknown fields are ignored, a missing
  or wrong one is None.
- Ask no more often than once a minute, one connection per ask, always closed.
- `report.py` and `hub.py` don't import Home Assistant.
- Public repository: no real host names, addresses, keys or personal details. Use `example.org` and
  `192.0.2.0/24`.
- Tests never touch a real hub, Home Assistant, library, ssh file or configuration.
- Every text a person reads is in `translations/`, in English and Dutch alike.
- Behaviour a user notices goes in README.md and CHANGELOG.md. The version is in `manifest.json`.

## Check

    python3 tests/run.py

README.md, "Develop", says what to install. One test run at a time. CI also runs hassfest and the
HACS validation.
