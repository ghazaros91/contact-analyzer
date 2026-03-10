## Contact Texter (Telethon)

Simple Telethon userbot that reads members of a Telegram group and sends each of them a "hello" message (or any custom text).

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

### 2. Configure environment variables

Create a `.env` file in the project root (re‑use your existing one if you already have it) with at least:

```bash
TELEGRAM_API_ID=123456
TELEGRAM_API_HASH=your_api_hash_here
TELEGRAM_PHONE=+1234567890        # phone number with country code
TELEGRAM_GROUP=groupusername      # e.g. "mygroup" or an invite link
TELEGRAM_MESSAGE_TEXT=Hello       # optional, defaults to "Hello"
TELEGRAM_SEND=0                  # safety: set to 1 to actually send
```

You can get `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` from `https://my.telegram.org` → **API development tools**.

### 3. Run the script

```bash
python main.py
```

- On the first run, Telethon will ask for the login code sent to your Telegram account.
- By default it runs in **dry-run mode** (prints who it would message). Set `TELEGRAM_SEND=1` to actually send.
- It stores already-messaged user IDs in `contact-texter/.data/messaged_user_ids.json` to avoid duplicates across runs.

### Invite links (optional)

If `TELEGRAM_GROUP` is an invite link like `https://t.me/+HASH` or `https://t.me/joinchat/HASH`, the script will only join/import it if you set:

```bash
TELEGRAM_JOIN_INVITE=1
```

### Notes / Warnings

- This uses a **user account**, not a bot token. Telegram bots cannot initiate chats with arbitrary users.
- Mass messaging can cause your account to be limited or banned. Use very conservative rate limits and only message users in ways that comply with Telegram's Terms of Service and local laws.

