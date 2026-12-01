# Omabook for Home Assistant

A [Home Assistant](https://www.home-assistant.io/) integration that shows the health of an
[Omabook](https://github.com/jellespijker/omabook) hub and your reading. It is read-only: it asks the
hub for one report and can do nothing else there.

## What you need

- An Omabook hub, version 0.10.0 or newer. Update Omabook on **every** computer that syncs with it
  first: an older one may not say which books are private, and those would then count in the report
  ([what is left out](https://github.com/jellespijker/omabook/blob/main/docs/hub-report.md#what-is-left-out)).
- Home Assistant 2026.10 or newer, able to reach the hub's own ssh server (port 2222 for the hub's
  container). A hub whose ssh lets clients in without keys (Tailscale SSH) takes no observer.
- A computer linked to the hub, to add Home Assistant there.

## Install

With [HACS](https://hacs.xyz/):

1. HACS, the menu at the top right, **Custom repositories**: add
   `https://github.com/jellespijker/omabook-homeassistant` with the type **Integration**.
2. Search for **Omabook**, download it, and restart Home Assistant.

By hand: copy `custom_components/omabook` into the `custom_components` folder of your Home Assistant
configuration (on Home Assistant OS, `/config/custom_components`, for instance with the Samba or
File editor add-on), and restart.

## Set up

1. **Settings > Devices & services > Add integration > Omabook.**
2. Enter the hub's address as ssh reaches it, its port (2222 for the container, usually 22 for a hub
   on your own ssh server) and its user (`omabook` for the container).
3. Home Assistant makes an ssh key of its own and shows the public half. On a computer linked to the
   hub, run the command it shows:

       omabook hub observer add "ssh-ed25519 AAAA..." --library Books

   `--library` names the one library whose reading Home Assistant is told. Add `--titles` to also
   send book titles and the current book's cover (read [Privacy](#privacy) first). A hub other than
   the only one the computer is linked to goes at the end of the command.
4. The command prints the hub's ssh host key fingerprint, such as `ssh-ed25519 SHA256:...`. Paste it
   into Home Assistant. Home Assistant connects only to a server with that host key.

Keep the window open between steps 3 and 4. If you close it, the key is thrown away: remove that
observer (`omabook hub observer list`, then `omabook hub observer remove <fingerprint>`) and start
again.

If the command can't show the host key, run `ssh-keygen -lf` on the hub on its sshd's public host
key (such as `/etc/ssh/ssh_host_ed25519_key.pub`). Don't take the fingerprint from a connection made
from elsewhere: comparing it with what the hub itself says is what keeps an impostor out.

Set the hub's time zone to yours (`TZ` in the container's `compose.yaml`): "today" and your streak
follow the hub's days.

## What you get

One device for each hub.

| Entity | What it shows |
|---|---|
| Hub status | Running, down, or not answering. Unless it is running, only this, the version and the report time are known |
| Hub version, Report time | Diagnostics. Figures can be 30 seconds old |
| Background work | Idle, running or no model available. While running, attributes say what and how far, with the title if titles are sent |
| Work progress, Books waiting | How far the job under way is, and how many books are due |
| Recent failures | How many failed in the last 7 days (at most 10), with each one's code and time in the attributes |
| Backup problem, Backups set up, Last snapshot | The hub's snapshots; the warnings standing are attributes |
| Current book, Current cover | Only with `--titles`. A book may have no cover |
| Reading progress, Last read | Of the book most recently read |
| Books being read, Reading time today and this year | |
| Reading streak, Longest reading streak, Books finished this year | |
| Reading goal progress | In percent, with the goal's kind, target and count as attributes. Unknown without a goal |

Private books are left out of everything by the hub. The reading holds what your computers have
synced to the hub.

Entities are **unavailable** when the hub can't be reached or refuses, and the reading's when the hub
no longer keeps the chosen library.

## Options

**Configure** on the integration sets the minutes between reports: 5 by default, from 1 to 60. The
hub answers one observer at most 10 times a minute; a refresh you ask for within a minute of the last
one gives the same figures.

**Reconfigure** changes the hub's address, port or user. The key and the pinned host key stay.

Set up each hub once, and give each reader of a hub a key of its own.

## When Home Assistant asks you to act

Home Assistant stops asking the hub, and asks you to configure it again, when:

- **The hub's host key changed.** Nothing but the start of an ssh connection went to the server
  that showed the other key. Find out why first: if you didn't rebuild or move the hub, someone may
  be answering in its place. Ask the hub itself for its fingerprint, for the container:

      docker compose exec hub ssh-keygen -lf /var/lib/omabook-hub/ssh/ssh_host_ed25519_key.pub

  and paste that. A rebuilt hub may have lost its observers too: then also add Home Assistant again.
- **The key was refused**, because the observer was removed or the hub lost its state. Add it again
  with the command shown, then submit, with the field empty if the host key stayed the same. The
  command sets the library and `--titles` anew, so give both as you want them.

Until you do, nothing more is asked, also when the cause has gone away by itself.

A repair notice also appears when the hub sends a newer report than this integration reads: update
the integration.

## Privacy

- **Home Assistant keeps history.** Titles sent while the observer was added with `--titles` stay in
  Home Assistant's recorder database, logbook and backups after you opt out again. To opt out, run
  `omabook hub observer add` with the same key (**Reconfigure** shows it) and without `--titles`; to
  remove what was recorded, use the `recorder.purge_entities` action on the Omabook entities, and
  mind older backups and anything you export to. Titles are in the current book's state and in the
  attributes of Background work and Recent failures.
- Everyone who can use your Home Assistant can see these entities. So can whatever you connect it to
  (cloud, voice assistants, exports to other databases).
- The private key is made in Home Assistant and kept, unencrypted, in its configuration storage, and
  so in its backups. It can only ask for the report. It isn't shown in logs, diagnostics or
  attributes.
- Diagnostics hold figures and codes: no titles, covers, address, user or keys.
- A hub on your own ssh server has none of the container's limits on an observer's connections: see
  [Asking](https://github.com/jellespijker/omabook/blob/main/docs/hub-report.md#asking).

## Remove

Delete the integration in Home Assistant, then remove its key from the hub:
`omabook hub observer list`, then `omabook hub observer remove <fingerprint>`.

## Develop

The tests run the integration in a test Home Assistant against an ssh server of their own on this
computer. They need Python 3.14.2 or newer and about 1 GB of packages:

    python3 -m venv ~/.local/share/omabook-homeassistant/venv
    ~/.local/share/omabook-homeassistant/venv/bin/pip install -r requirements_test.txt
    python3 tests/run.py

`tests/run.py` also takes the packages from the Python that runs it, from `.venv` in the checkout, or
from the virtualenv that `OMABOOK_HA_VENV` names. See [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE). The icon is Omabook's.
