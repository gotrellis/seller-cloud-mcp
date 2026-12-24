"""Connection settings, read from the environment the server is started with."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit


class ConfigError(ValueError):
    pass


_HOST = re.compile(r"^(?:[a-z0-9-]+\.)+sellercloud\.(?:com|us)$")
_TEAM = re.compile(r"^[A-Za-z0-9_-]+$")


def normalize_api_url(url: str) -> str:
    """The tenant's REST root, without ``/api`` or a trailing slash.

    Only an https Sellercloud host is accepted: the username and password are posted to this address.
    """
    parts = urlsplit(url.strip())
    try:
        port = parts.port
    except ValueError:
        port = -1
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not _HOST.match(host) or port not in (None, 443) or parts.username:
        raise ConfigError(
            "SELLERCLOUD_API_URL must be the REST endpoint of a Sellercloud server, "
            "for example https://xx.api.sellercloud.com/rest"
        )
    path = parts.path.rstrip("/").removesuffix("/api").rstrip("/")
    return f"https://{host}{path or '/rest'}"


@dataclass(frozen=True)
class Settings:
    username: str
    password: str = field(repr=False)
    api_url: str | None = None
    team: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        username = env.get("SELLERCLOUD_USERNAME", "").strip()
        password = env.get("SELLERCLOUD_PASSWORD", "")
        url = env.get("SELLERCLOUD_API_URL", "").strip()
        team = env.get("SELLERCLOUD_TEAM", "").strip()
        missing = [
            name
            for name, value in (("SELLERCLOUD_USERNAME", username), ("SELLERCLOUD_PASSWORD", password))
            if not value
        ]
        if not url and not team:
            missing.append("SELLERCLOUD_TEAM (or SELLERCLOUD_API_URL)")
        if missing:
            raise ConfigError(f"Sellercloud is not configured. Missing: {', '.join(missing)}.")
        if not url and not _TEAM.match(team):
            raise ConfigError("SELLERCLOUD_TEAM may only contain letters, digits, hyphens and underscores.")
        return cls(
            username=username,
            password=password,
            api_url=normalize_api_url(url) if url else None,
            team=team or None,
        )
