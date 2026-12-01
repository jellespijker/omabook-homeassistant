# Changelog

## 1.0.0 (unreleased)

First version (#1).

- Set up with the hub's address, port and user: Home Assistant makes its own key, and pins the hub's
  ssh host key by the fingerprint `omabook hub observer add` prints.
- Asks for the hub's report (version 1, Omabook 0.10.0) every 5 minutes, adjustable from 1 to 60.
- Entities for the hub's status, background work, recent failures and backups, and for the reading,
  with the current book and its cover when the observer was added with titles.
- Stops asking and asks to be configured again when the host key changes or the key is refused.
- Diagnostics without titles, covers, addresses or keys. English and Dutch.
