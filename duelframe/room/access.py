"""DuelFrame's desktop endpoint is separate from the SDK worker's local lobby."""

import ipaddress
import os
from pathlib import Path
import re
import secrets


DEFAULT_KEY = "duelframe-local"
KEY_ENV = "DUELFRAME_ROOM_KEY"


def child_environment(**settings):
    env = dict(os.environ, **settings)
    env.pop(KEY_ENV, None)
    return env


class AccessError(ValueError):
    """Safe for the activity log. Never include a key or an Authorization header."""


def loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def read_key(path=None):
    """Read only one token. A specified but empty or unreadable file must fail."""
    # Do not pass the secret to spawned game helpers or agent subprocesses.
    value = os.environ.pop(KEY_ENV, None)
    if path is not None:
        try:
            return validate(Path(path).read_bytes().decode("ascii").rstrip("\r\n"))
        except (OSError, UnicodeError):
            raise AccessError("Cannot read Room key file") from None
    return None if value is None else validate(value)


def validate(key):
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", key) or len(key) > 512:
        raise AccessError("Invalid Room key format")
    return key


def resolve(host, key):
    if key is not None:
        validate(key)
    if not loopback(host) and key in (None, DEFAULT_KEY):
        raise AccessError("A private Room key is required outside localhost")
    return DEFAULT_KEY if key is None else key


def client_key(address, key):
    value = resolve(address.hostname, key)
    if address.scheme != "https" and not loopback(address.hostname):
        try:
            ip = ipaddress.ip_address(address.hostname)
        except ValueError:
            ip = None
        # HTTP is for explicitly addressed, trusted private LANs only.
        if ip is None or not any(ip in ipaddress.ip_network(block) for block in
                   ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
            raise AccessError("Use HTTPS for a remote Room server")
    return value


def headers(key):
    return {"Authorization": "Bearer " + key}


def accepts(values, key):
    if len(values) != 1:
        return False
    scheme, _, value = values[0].partition(" ")
    return scheme.lower() == "bearer" and value.isascii() and secrets.compare_digest(value, key)
