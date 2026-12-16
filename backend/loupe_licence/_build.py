"""Values fixed when an image is built (licence/tools/harden.py). No setting changes them at run time."""
ENFORCED = False
LICENCE_KEYS: dict[str, str] = {}  # key id -> base64 Ed25519 public key
RELEASE_KEYS: dict[str, str] = {}  # signs the list of shipped files
SERVER_URL = ""
SERVER_CERT = ""  # PEM; the only certificate the check-in accepts
SHIPPED_LIST = ""  # path of the signed file list inside the image
