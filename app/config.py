"""Settings, read from environment variables or a local .env file."""

from urllib.parse import quote

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    tester_key: SecretStr = SecretStr("")
    proxies: SecretStr = SecretStr("")

    # Chirp's own limits per minute, from its ratelimit-* headers.
    ip_limit: int = 90  # lookups and new sessions, per IP address
    # Searches and bot checks, also shared by all sessions on one address. Chirp says 10, but
    # answers the 9th and 10th with fake posts. It does the same when searches come too fast.
    client_limit: int = 8
    search_gap_seconds: float = 0.5

    proxy_rest_seconds: float = 5.0
    request_timeout_seconds: float = 10.0
    max_retries: int = 2

    lookup_cache_seconds: float = 600
    search_cache_seconds: float = 30

    def proxy_urls(self) -> list[str]:
        return [
            parse_proxy(entry)
            for entry in self.proxies.get_secret_value().replace("\n", ",").split(",")
            if entry.strip()
        ]


def parse_proxy(entry: str) -> str:
    """Turn host:port:username:password into a proxy URL."""
    parts = entry.strip().split(":", 3)
    if len(parts) != 4 or not all(parts):
        # The entry itself stays out of the message because it holds a password.
        raise ValueError("Each proxy must look like host:port:username:password")
    host, port, username, password = parts
    return f"http://{quote(username, safe='')}:{quote(password, safe='')}@{host}:{int(port)}"
