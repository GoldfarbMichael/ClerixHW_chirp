"""Settings, read from environment variables or a local .env file."""

from urllib.parse import quote, urlsplit

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

FAKE_HOSTS = {"127.0.0.1", "localhost", "fake"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    tester_key: SecretStr = SecretStr("")
    proxies: SecretStr = SecretStr("")
    # The default is the fake Chirp, so the real key window never starts by accident.
    chirp_base_url: str = "http://127.0.0.1:9000"

    # Guesses until we have measured Chirp's real limits.
    rate_per_proxy: float = 5.0
    proxy_rest_seconds: float = 5.0
    request_timeout_seconds: float = 10.0
    max_retries: int = 2

    lookup_cache_seconds: float = 600
    search_cache_seconds: float = 30

    @property
    def is_fake(self) -> bool:
        return urlsplit(self.chirp_base_url).hostname in FAKE_HOSTS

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
