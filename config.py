import os
from dataclasses import dataclass
from typing import Optional

from dotenv import load_dotenv


load_dotenv()


def _getenv_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


def _getenv_int(name: str) -> Optional[int]:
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
class Settings:
    api_id: int
    api_hash: str
    phone: str
    group: str
    message_text: str
    session_name: str
    send_enabled: bool
    join_invite_links: bool
    rate_limit_seconds: float
    max_users: Optional[int]


def load_settings() -> Settings:
    api_id = _getenv_int("TELEGRAM_API_ID")
    api_hash = os.getenv("TELEGRAM_API_HASH", "").strip()
    phone = os.getenv("TELEGRAM_PHONE", "").strip()
    group = os.getenv("TELEGRAM_GROUP", "").strip()
    message_text = os.getenv("TELEGRAM_MESSAGE_TEXT", "Hello").strip() or "Hello"
    session_name = os.getenv("TELEGRAM_SESSION", "contact_texter").strip() or "contact_texter"

    # Safety: dry-run by default unless explicitly enabled
    send_enabled = _getenv_bool("TELEGRAM_SEND", default=False)

    # Optional: allow joining via invite links (side-effect)
    join_invite_links = _getenv_bool("TELEGRAM_JOIN_INVITE", default=False)

    rate_limit_seconds = _getenv_float("TELEGRAM_RATE_LIMIT_SECONDS", default=5.0)
    max_users = _getenv_int("TELEGRAM_MAX_USERS")

    missing = []
    if api_id is None:
        missing.append("TELEGRAM_API_ID")
    if not api_hash:
        missing.append("TELEGRAM_API_HASH")
    if not group:
        missing.append("TELEGRAM_GROUP")

    if missing:
        raise RuntimeError(
            "Missing required environment variables: " + ", ".join(missing)
        )

    print(api_id)
    print(api_hash)
    print(phone)
    print(group)
    print(message_text)
    print(session_name)
    print(send_enabled)
    print(join_invite_links)
    print(rate_limit_seconds)
    print(max_users)

    return Settings(
        api_id=api_id,
        api_hash=api_hash,
        phone=phone,
        group=group,
        message_text=message_text,
        session_name=session_name,
        send_enabled=send_enabled,
        join_invite_links=join_invite_links,
        rate_limit_seconds=rate_limit_seconds,
        max_users=max_users,
    )
