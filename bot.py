import asyncio
import json
import random
import re
from dataclasses import asdict
from pathlib import Path
from typing import Optional, Set, Tuple

from telethon import TelegramClient
from telethon.errors import (
    ChatAdminRequiredError,
    FloodWaitError,
    InviteHashExpiredError,
    InviteHashInvalidError,
    PeerFloodError,
    UserPrivacyRestrictedError,
)
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest

from config import Settings, load_settings


DATA_DIR = Path(__file__).resolve().parent / ".data"
MESSAGED_PATH = DATA_DIR / "messaged_user_ids.json"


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
            # Support invite links in TELEGRAM_GROUP.
            # First, check the invite *without joining* (no side-effects). If already joined, Telethon
            # returns the chat directly. If not joined, only join when TELEGRAM_JOIN_INVITE=1.
            try:
                invite_info = await client(CheckChatInviteRequest(invite_hash))
            except (InviteHashInvalidError, InviteHashExpiredError) as e:
                raise RuntimeError(
                    "TELEGRAM_GROUP invite link is invalid or expired. Please provide a valid invite link, "
                    "or set TELEGRAM_GROUP to a group @username / numeric id."
                ) from e

            if hasattr(invite_info, "chat"):
                # ChatInviteAlready -> you are already a participant
                group_entity = invite_info.chat
            elif settings.join_invite_links:
                imported = await client(ImportChatInviteRequest(invite_hash))
                group_entity = imported.chats[0]
            else:
                raise RuntimeError(
                    "TELEGRAM_GROUP is an invite link for a group you haven't joined yet. "
                    "To auto-join via invite, set TELEGRAM_JOIN_INVITE=1."
                )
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
            print(f"{'[SEND]' if settings.send_enabled else '[DRY] '} -> {user.id} {label}")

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
