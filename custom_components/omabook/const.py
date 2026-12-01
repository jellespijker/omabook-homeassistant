"""Names and limits shared by the integration."""

from typing import Final

DOMAIN: Final = "omabook"

CONF_USERNAME: Final = "username"
CONF_PRIVATE_KEY: Final = "private_key"
CONF_PUBLIC_KEY: Final = "public_key"
# The pinned ssh host key: its SHA256 fingerprint and its kind of key.
CONF_HOST_KEY: Final = "host_key"
CONF_HOST_KEY_TYPE: Final = "host_key_type"
CONF_FINGERPRINT: Final = "fingerprint"
CONF_SCAN_INTERVAL: Final = "scan_interval"

# Omabook's hub in a container listens here, as the user omabook.
DEFAULT_PORT: Final = 2222
DEFAULT_USERNAME: Final = "omabook"

# Minutes between two reports.
DEFAULT_SCAN_INTERVAL: Final = 5
MIN_SCAN_INTERVAL: Final = 1
MAX_SCAN_INTERVAL: Final = 60

# The hub asks to be asked no more often than once a minute. Home Assistant
# may run a one-minute poll up to a second early, hence a little under 60.
MIN_ASK_GAP: Final = 55.0
