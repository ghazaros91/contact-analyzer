import asyncio
import json
import random
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional, Set, Tuple

from telethon import TelegramClient
from telethon.errors import (
    ChatAdminRequiredError,
    FloodWaitError,
    PeerFloodError,
    UserPrivacyRestrictedError,
)
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest
from telethon.tl.types import ChatInviteAlready

from config import Settings, load_settings


DATA_DIR = Path(__file__).resolve().parent / "data"
MESSAGED_PATH = DATA_DIR / "messaged_user_ids.json"
ANALYSIS_DIR = DATA_DIR / "analysis"
BIOS_LOG_PATH = ANALYSIS_DIR / "bios.jsonl"
PHOTOS_LOG_PATH = ANALYSIS_DIR / "photos.jsonl"


def _normalize_group_identifier(raw: str) -> Tuple[str, Optional[str]]:
    """
    Returns (identifier, invite_hash)
    - identifier: suitable for get_entity() (username, @username, numeric id, etc.)
    - invite_hash: if input is an invite link like https://t.me/+HASH or joinchat/HASH
    """
    value = raw.strip()
    value = re.sub(r"^https?://", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^t\.me/", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^telegram\.me/", "", value, flags=re.IGNORECASE)

    # Invite links can look like: +HASH or joinchat/HASH
    if value.startswith("+"):
        return raw.strip(), value[1:]
    if value.lower().startswith("joinchat/"):
        return raw.strip(), value.split("/", 1)[1]

    # Username links: /groupname or @groupname
    value = value.strip("/")
    return value, None


def _load_messaged_ids() -> Set[int]:
    if not MESSAGED_PATH.exists():
        return set()
    try:
        payload = json.loads(MESSAGED_PATH.read_text(encoding="utf-8"))
        ids = payload.get("user_ids", [])
        if not isinstance(ids, list):
            return set()
        return {int(x) for x in ids}
    except Exception:
        # If the file is corrupted, don't crash; start fresh.
        return set()


def _save_messaged_ids(settings: Settings, ids: Set[int]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "settings_snapshot": {
            "group": settings.group,
            "message_text": settings.message_text,
            "session_name": settings.session_name,
        },
        "user_ids": sorted(ids),
    }
    MESSAGED_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class BioLogEntry:
    user_id: int
    username: Optional[str]
    about: Optional[str]
    common_chats_count: int


@dataclass(frozen=True)
class PhotoLogEntry:
    user_id: int
    username: Optional[str]
    success: bool
    photo_path: Optional[str]
    photo_file_size_bytes: Optional[int]
    photo_id: Optional[Any]
    photo_type: Optional[str]
    error: Optional[str]


def _normalize_optional_str(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


async def analyze_contacts(client: TelegramClient, user: Any) -> None:
    """
    Reads per-user bio and profile picture and appends JSONL logs.

    - Bios: always logged (if Telegram provides `user.about`).
    - Pictures: logged only if we successfully download a profile photo.
    """
    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)

    user_id = int(getattr(user, "id", 0))
    username = _normalize_optional_str(getattr(user, "username", None))
    about = _normalize_optional_str(getattr(user, "about", None))
    common_chats_count = max(int(getattr(user, "common_chats_count", 0) or 0), 0)

    bio_entry = BioLogEntry(
        user_id=user_id,
        username=username,
        about=about,
        common_chats_count=common_chats_count,
    )
    with BIOS_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(bio_entry), ensure_ascii=False) + "\n")

    photo = getattr(user, "photo", None)
    if not photo:
        return

    photo_type = photo.__class__.__name__
    photo_id = getattr(photo, "photo_id", None)
    # If Telegram says "empty photo", skip download attempts.
    if photo_type.lower().endswith("emptyphoto") or photo_id is None:
        return

    photos_dir = ANALYSIS_DIR / "photos"
    photos_dir.mkdir(parents=True, exist_ok=True)
    photo_path = photos_dir / f"{user_id}.jpg"

    # Cache: if we already have a downloaded photo, treat as success and just log.
    if photo_path.exists() and photo_path.stat().st_size > 0:
        entry = PhotoLogEntry(
            user_id=user_id,
            username=username,
            success=True,
            photo_path=str(photo_path),
            photo_file_size_bytes=photo_path.stat().st_size,
            photo_id=photo_id,
            photo_type=photo_type,
            error=None,
        )
        with PHOTOS_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
        return

    try:
        downloaded_to = await client.download_profile_photo(user, file=str(photo_path))
    except Exception as exc:
        # For this request, we only log successful picture downloads.
        return

    saved = Path(downloaded_to) if downloaded_to else photo_path
    if not saved.exists() or saved.stat().st_size <= 0:
        return

    entry = PhotoLogEntry(
        user_id=user_id,
        username=username,
        success=True,
        photo_path=str(saved),
        photo_file_size_bytes=saved.stat().st_size,
        photo_id=photo_id,
        photo_type=photo_type,
        error=None,
    )
    with PHOTOS_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")


async def send_hello_to_group_members(
    rate_limit_seconds: Optional[float] = None,
    max_users: Optional[int] = None,
) -> None:
    """
    Logs in as a *real Telegram user* (Telethon) and DMs group members.

    Safety defaults:
    - Does NOT send anything unless TELEGRAM_SEND=1.
    - Persists messaged IDs to avoid duplicates across runs.
    """
    settings = load_settings()
    effective_rate_limit = settings.rate_limit_seconds if rate_limit_seconds is None else rate_limit_seconds
    effective_max_users = settings.max_users if max_users is None else max_users

    group_identifier, invite_hash = _normalize_group_identifier(settings.group)

    client = TelegramClient(settings.session_name, settings.api_id, settings.api_hash)
    await client.connect()
    if not await client.is_user_authorized():
        # start() will prompt for login code (and optionally password) in terminal
        await client.start(phone=settings.phone or None)

    try:
        if invite_hash:
            # If the user is already in the group, we can resolve it without joining.
            try:
                invite_info = await client(CheckChatInviteRequest(invite_hash))
                if isinstance(invite_info, ChatInviteAlready):
                    group_entity = invite_info.chat
                else:
                    # Not yet joined. Historically this required TELEGRAM_JOIN_INVITE=1, but that prevented
                    # "read from group link" workflows. We now join by default when given an invite link.
                    if not settings.join_invite_links:
                        print(
                            "Note: TELEGRAM_GROUP is an invite link; auto-joining to read members. "
                            "Set TELEGRAM_JOIN_INVITE=0 to disallow joining (will fail if not already a member)."
                        )
                    imported = await client(ImportChatInviteRequest(invite_hash))
                    group_entity = imported.chats[0]
            except Exception:
                # Fallback: attempt join directly (works for many invite links)
                imported = await client(ImportChatInviteRequest(invite_hash))
                group_entity = imported.chats[0]
        else:
            group_entity = await client.get_entity(group_identifier)

        already_messaged = _load_messaged_ids()
        sent_count = 0
        scanned_count = 0

        print("=== Contact Texter (Userbot) ===")
        print(f"Group: {settings.group}")
        print(f"Message: {settings.message_text!r}")
        print(f"Mode: {'SEND' if settings.send_enabled else 'DRY-RUN'} (set TELEGRAM_SEND=1 to actually send)")
        print(f"Rate limit: {effective_rate_limit}s")
        if effective_max_users is not None:
            print(f"Max users: {effective_max_users}")
        print(f"State file: {MESSAGED_PATH}")
        print("================================")

        async for user in client.iter_participants(group_entity):
            scanned_count += 1

            # Skip obvious non-targets
            if getattr(user, "bot", False):
                continue
            if getattr(user, "deleted", False):
                continue
            if user.id in already_messaged:
                continue

            if effective_max_users is not None and sent_count >= effective_max_users:
                print(f"Reached max users ({effective_max_users}). Stopping.")
                break

            label = f"{getattr(user, 'username', None) or ''}".strip()
            label = f"@{label}" if label else ""
            print(f"{'[SEND]' if settings.send_enabled else ''} {label}")             
            await analyze_contacts(client, user)

            if settings.send_enabled:
                try:
                    await client.send_message(user.id, settings.message_text)
                    already_messaged.add(int(user.id))
                    sent_count += 1
                    if sent_count % 10 == 0:
                        _save_messaged_ids(settings, already_messaged)
                except UserPrivacyRestrictedError:
                    # Can't message due to user's privacy settings
                    continue
                except FloodWaitError as e:
                    wait_for = int(getattr(e, "seconds", 0)) or int(effective_rate_limit)
                    print(f"Flood wait: sleeping {wait_for}s")
                    await asyncio.sleep(wait_for)
                except PeerFloodError:
                    raise RuntimeError(
                        "Telegram flagged your account for aggressive messaging (PeerFlood). "
                        "Stop now and use a much slower rate limit / fewer recipients."
                    )

                # Conservative delay with jitter
                await asyncio.sleep(effective_rate_limit * random.uniform(0.85, 1.25))

        _save_messaged_ids(settings, already_messaged)
        print(f"Done. Scanned {scanned_count} users; newly messaged {sent_count}.")

    except ChatAdminRequiredError as e:
        raise RuntimeError(
            "Telegram restricted participant access for this group (admin permissions may be required)."
        ) from e
    finally:
        await client.disconnect()
