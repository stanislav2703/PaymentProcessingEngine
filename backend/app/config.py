from dataclasses import dataclass
from os import environ
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    database_url: str
    origin: str
    secure_cookie: bool

    @classmethod
    def from_env(cls) -> "Settings":
        origin = environ.get("APP_ORIGIN", "http://localhost:8787").rstrip("/")
        parsed = urlsplit(origin)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.path:
            raise ValueError("APP_ORIGIN must specify exactly one HTTP origin")
        return cls(environ["DATABASE_URL"], origin, parsed.scheme == "https")
