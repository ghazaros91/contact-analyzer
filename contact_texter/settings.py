import os
from dataclasses import dataclass

from dotenv import load_dotenv


load_dotenv()


def _getenv_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _getenv_int(name: str) -> int | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer; got {raw!r}") from exc


def _getenv_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a float; got {raw!r}") from exc


@dataclass(frozen=True)
class ContactTextSettings:
    api_id: int
    api_hash: str
    phone: str
    session_name: str
    send_enabled: bool
    add_enabled: bool
    rate_limit_seconds: float
    max_users: int | None


def load_contact_text_settings() -> ContactTextSettings:
    api_id = _getenv_int("TELEGRAM_API_ID")
    api_hash = os.getenv("TELEGRAM_API_HASH", "").strip()
    phone = os.getenv("TELEGRAM_PHONE", "").strip()
    session_name = os.getenv("TELEGRAM_SESSION", "contact_texter").strip() or "contact_texter"
    send_enabled = _getenv_bool("TELEGRAM_SEND", default=False)
    add_enabled = _getenv_bool("TELEGRAM_ADD", default=False)
    rate_limit_seconds = _getenv_float("TELEGRAM_RATE_LIMIT_SECONDS", default=5.0)
    max_users = _getenv_int("TELEGRAM_MAX_USERS")

    missing = []
    if api_id is None:
        missing.append("TELEGRAM_API_ID")
    if not api_hash:
        missing.append("TELEGRAM_API_HASH")
    if missing:
        raise RuntimeError("Missing required environment variables: " + ", ".join(missing))

    return ContactTextSettings(
        api_id=api_id,
        api_hash=api_hash,
        phone=phone,
        session_name=session_name,
        send_enabled=send_enabled,
        add_enabled=add_enabled,
        rate_limit_seconds=rate_limit_seconds,
        max_users=max_users,
    )
