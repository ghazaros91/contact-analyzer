import asyncio
import random
import re
import sqlite3
import time
from pathlib import Path

# Minimum seconds between Telegram invite/add-user RPCs (InviteToChannel / AddChatUser).
INVITE_MIN_INTERVAL_SECONDS = 15.0

from telethon import TelegramClient
from telethon import utils as telethon_utils
from telethon.errors import (
    ChatAdminRequiredError,
    FloodWaitError,
    PeerFloodError,
    PeerIdInvalidError,
    UserNotParticipantError,
    UserAlreadyParticipantError,
    UserBlockedError,
    UserNotMutualContactError,
    UserPrivacyRestrictedError,
    UsernameInvalidError,
    UsernameNotOccupiedError,
)
from telethon.errors.rpcbaseerrors import ForbiddenError
from telethon.tl.functions.channels import InviteToChannelRequest
from telethon.tl.functions.messages import AddChatUserRequest, CheckChatInviteRequest, ImportChatInviteRequest
from telethon.tl.types import ChatInviteAlready

from .contacts import load_contacts_file
from .settings import load_contact_text_settings


async def _wait_invite_rate_limit(invite_last_monotonic: list[float | None] | None) -> None:
    if not invite_last_monotonic:
        return
    prev = invite_last_monotonic[0]
    if prev is None:
        return
    elapsed = time.monotonic() - prev
    wait = INVITE_MIN_INTERVAL_SECONDS - elapsed
    if wait > 0:
        print(f"[INVITE-WAIT] pacing invites (max 1 / {INVITE_MIN_INTERVAL_SECONDS:.0f}s): sleeping {wait:.1f}s")
        await asyncio.sleep(wait)


def _mark_invite_rpc_finished(invite_last_monotonic: list[float | None] | None) -> None:
    if invite_last_monotonic is not None:
        invite_last_monotonic[0] = time.monotonic()


async def _sleep_with_random_delay(
    base_seconds: float,
    min_multiplier: float,
    max_multiplier: float,
    *,
    reason: str | None = None,
) -> None:
    delay = max(0.5, base_seconds * random.uniform(min_multiplier, max_multiplier))
    if reason:
        print(f"[WAIT] {reason}: sleeping {delay:.1f}s")
    await asyncio.sleep(delay)


async def _connect_with_retry(client: TelegramClient, *, retries: int = 4, initial_delay_seconds: float = 0.8) -> None:
    """
    Retry Telethon connect when its SQLite session is temporarily locked.
    """
    delay = initial_delay_seconds
    for attempt in range(1, retries + 2):
        try:
            await client.connect()
            return
        except sqlite3.OperationalError as exc:
            # Telethon stores session state in sqlite; concurrent clients can hold a write lock.
            if "database is locked" not in str(exc).lower():
                raise
            if attempt > retries:
                raise RuntimeError(
                    "Telegram session database is locked. "
                    "Close other scripts using this TELEGRAM_SESSION and try again, "
                    "or set a unique TELEGRAM_SESSION value for this script."
                ) from exc
            await asyncio.sleep(delay)
            delay *= 2


def _normalize_group_identifier(raw: str) -> tuple[str, str | None]:
    value = raw.strip()
    value = re.sub(r"^https?://", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^t\.me/", "", value, flags=re.IGNORECASE)
    value = re.sub(r"^telegram\.me/", "", value, flags=re.IGNORECASE)

    if value.startswith("+"):
        return raw.strip(), value[1:]
    if value.lower().startswith("joinchat/"):
        return raw.strip(), value.split("/", 1)[1]

    return value.strip("/"), None


async def _resolve_group_entity(client: TelegramClient, raw_group_link: str):
    group_identifier, invite_hash = _normalize_group_identifier(raw_group_link)
    if invite_hash:
        try:
            invite_info = await client(CheckChatInviteRequest(invite_hash))
            if isinstance(invite_info, ChatInviteAlready):
                return invite_info.chat
        except Exception:
            pass
        imported = await client(ImportChatInviteRequest(invite_hash))
        return imported.chats[0]
    return await client.get_entity(group_identifier)


async def _try_add_contact_to_group(
    client: TelegramClient,
    group_entity,
    contact: str,
    rate_limit_seconds: float,
    invite_last_monotonic: list[float | None] | None = None,
) -> bool:
    try:
        resolved_input = await client.get_input_entity(contact)
        user_input = telethon_utils.get_input_user(resolved_input)
    except (ValueError, PeerIdInvalidError, UsernameInvalidError, UsernameNotOccupiedError):
        print(f"[ADD-SKIP] Cannot resolve {contact} to a Telegram account.")
        return False
    except TypeError:
        # Usernames can point to channels/bots; add-to-group requires a user entity.
        print(f"[ADD-SKIP] Cannot add {contact}: target is not a user account.")
        return False

    # Proactively check membership to avoid unnecessary invite calls.
    try:
        await client.get_permissions(group_entity, user_input)
        print(f"[ADD-SKIP] {contact} is already in the target group.")
        return True
    except UserNotParticipantError:
        # Expected when user is not in group yet.
        pass
    except (ChatAdminRequiredError, ForbiddenError):
        # Continue with add attempt; some groups restrict reading full participant info.
        pass
    except (TypeError, ValueError, PeerIdInvalidError):
        # Entity/participant check is unsupported in some chat types; fall back to add attempt.
        pass

    # Supergroups/channels use InviteToChannelRequest.
    try:
        group_input = await client.get_input_entity(group_entity)
        await _wait_invite_rate_limit(invite_last_monotonic)
        try:
            await client(InviteToChannelRequest(group_input, [user_input]))
        finally:
            _mark_invite_rpc_finished(invite_last_monotonic)
        print(f"[ADD] Added {contact} to target group.")
        return True
    except TypeError:
        # Basic groups cannot be handled via InviteToChannelRequest; fallback below.
        pass
    except UserAlreadyParticipantError:
        print(f"[ADD-SKIP] {contact} is already in the target group.")
        return True
    except ChatAdminRequiredError:
        print("[ADD-SKIP] Missing admin rights to add users to target group.")
        return False
    except FloodWaitError as exc:
        wait_for = int(getattr(exc, "seconds", 0)) or int(rate_limit_seconds)
        print(f"[ADD-WAIT] Flood wait while adding {contact}: sleeping {wait_for}s")
        await asyncio.sleep(wait_for)
        return False
    except ForbiddenError:
        print(f"[ADD-SKIP] Telegram forbids adding {contact} to this group.")
        return False
    except UserBlockedError:
        print(f"[ADD-SKIP] Cannot add {contact}: user blocked your account.")
        return False
    except UserPrivacyRestrictedError:
        print(f"[ADD-SKIP] Cannot add {contact}: privacy restrictions.")
        return False
    except UserNotMutualContactError:
        print(f"[ADD-SKIP] Cannot add {contact}: user is not a mutual contact.")
        return False
    except PeerFloodError as exc:
        raise RuntimeError(
            "Telegram flagged your account for aggressive actions while adding users (PeerFlood). "
            "Stop now and retry later with much lower volume."
        ) from exc

    # Basic groups use AddChatUserRequest.
    if not hasattr(group_entity, "id"):
        print(f"[ADD-SKIP] Unsupported target group entity for {contact}.")
        return False

    try:
        await _wait_invite_rate_limit(invite_last_monotonic)
        try:
            await client(AddChatUserRequest(chat_id=group_entity.id, user_id=user_input, fwd_limit=0))
        finally:
            _mark_invite_rpc_finished(invite_last_monotonic)
        print(f"[ADD] Added {contact} to target group.")
        return True
    except UserAlreadyParticipantError:
        print(f"[ADD-SKIP] {contact} is already in the target group.")
        return True
    except ChatAdminRequiredError:
        print("[ADD-SKIP] Missing admin rights to add users to target group.")
        return False
    except FloodWaitError as exc:
        wait_for = int(getattr(exc, "seconds", 0)) or int(rate_limit_seconds)
        print(f"[ADD-WAIT] Flood wait while adding {contact}: sleeping {wait_for}s")
        await asyncio.sleep(wait_for)
        return False
    except TypeError:
        print(f"[ADD-SKIP] Cannot add {contact}: unresolved user type for basic group add.")
        return False
    except UserBlockedError:
        print(f"[ADD-SKIP] Cannot add {contact}: user blocked your account.")
        return False
    except (ForbiddenError, UserPrivacyRestrictedError, UserNotMutualContactError, PeerIdInvalidError):
        print(f"[ADD-SKIP] Telegram rejected adding {contact} to target group.")
        return False
    except PeerFloodError as exc:
        raise RuntimeError(
            "Telegram flagged your account for aggressive actions while adding users (PeerFlood). "
            "Stop now and retry later with much lower volume."
        ) from exc


async def send_text_to_contacts(
    contacts_file: str | Path,
    text: str,
    rate_limit_seconds: float | None = None,
    max_users: int | None = None,
    group_link: str | None = None,
) -> None:
    """
    Sends the given text to users listed in contacts_file (one contact per line).

    Accepted contact formats:
    - username or @username
    - numeric Telegram user id
    - phone number (if visible/known to Telegram account)
    """
    if not text.strip():
        raise RuntimeError("Text message cannot be empty.")

    settings = load_contact_text_settings()
    contacts = load_contacts_file(contacts_file)

    effective_rate_limit = settings.rate_limit_seconds if rate_limit_seconds is None else rate_limit_seconds
    effective_max_users = settings.max_users if max_users is None else max_users

    client = TelegramClient(settings.session_name, settings.api_id, settings.api_hash)
    await _connect_with_retry(client)
    if not await client.is_user_authorized():
        await client.start(phone=settings.phone or None)

    target_group_entity = None
    if group_link and group_link.strip():
        target_group_entity = await _resolve_group_entity(client, group_link.strip())

    sent_count = 0
    skipped_count = 0
    failed_count = 0

    print("=== Contact Texter (From contacts.txt) ===")
    print(f"Contacts file: {contacts_file}")
    print(f"Contacts loaded: {len(contacts)}")
    print(f"Message: {text!r}")
    print(f"Mode: {'SEND' if settings.send_enabled else 'DRY-RUN'} (set TELEGRAM_SEND=1 to actually send)")
    print(f"Add mode: {'ADD' if settings.add_enabled else 'OFF'} (set TELEGRAM_ADD=1 to enable add-to-group)")
    print(f"Rate limit: {effective_rate_limit}s")
    if settings.add_enabled and group_link and group_link.strip():
        print(f"Invite pacing: at least {INVITE_MIN_INTERVAL_SECONDS:.0f}s between invite/add-user RPCs")
    print("Random pacing: add=1.4x-2.3x, message=1.8x-3.0x, between contacts=2.0x-3.4x")
    if group_link and group_link.strip():
        print(f"Target group (add-before-message): {group_link.strip()}")
    if effective_max_users is not None:
        print(f"Max users: {effective_max_users}")
    print("=========================================")

    invite_last_monotonic: list[float | None] = [None]
    try:
        for contact in contacts:
            if effective_max_users is not None and sent_count >= effective_max_users:
                print(f"Reached max users ({effective_max_users}). Stopping.")
                break

            try:
                if target_group_entity is not None:
                    if settings.add_enabled:
                        await _try_add_contact_to_group(
                            client=client,
                            group_entity=target_group_entity,
                            contact=contact,
                            rate_limit_seconds=effective_rate_limit,
                            invite_last_monotonic=invite_last_monotonic,
                        )
                        await _sleep_with_random_delay(
                            effective_rate_limit,
                            1.4,
                            2.3,
                            reason=f"post-add cooldown for {contact}",
                        )
                    else:
                        print(f"[ADD-OFF] Skipping add-to-group for: {contact}")

                if not settings.send_enabled:
                    print(f"[DRY-RUN] Would send to: {contact}")
                    skipped_count += 1
                    continue

                try:
                    await client.send_message(contact, text)
                    sent_count += 1
                    print(f"[SEND] {contact}")
                except (UserPrivacyRestrictedError, PeerIdInvalidError, UsernameInvalidError, UsernameNotOccupiedError):
                    failed_count += 1
                    print(f"[SKIP] Cannot message {contact} due to privacy/invalid contact.")
                    continue
                except FloodWaitError as e:
                    wait_for = int(getattr(e, "seconds", 0)) or int(effective_rate_limit)
                    print(f"[WAIT] Flood wait for {contact}: sleeping {wait_for}s")
                    await asyncio.sleep(wait_for)
                    failed_count += 1
                    continue
                except ForbiddenError as exc:
                    # Telegram can return 403 for contacts you cannot message (e.g. paid-only DMs).
                    failed_count += 1
                    if "ALLOW_PAYMENT_REQUIRED" in str(exc):
                        print(f"[SKIP] Cannot message {contact}: recipient requires paid messages.")
                    else:
                        print(f"[SKIP] Cannot message {contact}: Telegram returned 403 Forbidden.")
                    continue
                except PeerFloodError as exc:
                    raise RuntimeError(
                        "Telegram flagged your account for aggressive messaging (PeerFlood). "
                        "Stop now and use a much slower rate limit / fewer recipients."
                    ) from exc

                await _sleep_with_random_delay(
                    effective_rate_limit,
                    1.8,
                    3.0,
                    reason=f"post-message cooldown for {contact}",
                )
            finally:
                # Cool down after every contact attempt (success/failure/dry-run) to avoid burst behavior.
                await _sleep_with_random_delay(
                    effective_rate_limit,
                    2.0,
                    3.4,
                    reason=f"between-contact cooldown after {contact}",
                )
    finally:
        await client.disconnect()

    print(
        "Done. "
        f"Sent: {sent_count}, "
        f"Dry-run skipped: {skipped_count}, "
        f"Failed/skipped: {failed_count}."
    )
