## Contact Texter (Telethon)

Simple Telethon userbot that reads members of a Telegram group and sends each of them a "hello" message (or any custom text).

It also supports a separate package flow that sends a custom text to users listed in a `contacts.txt` file.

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

### Send to users from `contacts.txt`

Create `contacts.txt` in the project root (or pass another path) with one contact per line:

```txt
@username_one
username_two
+1234567890
123456789
```

Then run:

```bash
python send_from_contacts.py --contacts-file contacts.txt --text "Hello from script"
```

Notes:
- The message text is provided with `--text`.
- By default it runs in **dry-run mode**. Set `TELEGRAM_SEND=1` to actually send.
- Use `TELEGRAM_GROUP_TO_ADD` (or `--group-link`) if you want to add each contact to a group before messaging, and set `TELEGRAM_ADD=1` to enable that add step.
- `TELEGRAM_SEND` and `TELEGRAM_ADD` are independent safety switches.
- Optional overrides:
  - `--rate-limit-seconds 7`
  - `--max-users 20`

### Analyze scraped contacts for modeling relevance

If you have collected scrape logs via `bot.py` (bios + photos in `.data/analysis`), you can filter for modeling-relevant contacts:

```bash
python analyze_contacts.py --analysis-dir .data/analysis --output-file contacts_analyzed.txt
```

Optional:
- `--min-score 3` controls strictness (higher = fewer, stronger matches).
- Output format matches `contacts.txt` style (`@username` when available, fallback to numeric user ID).

Enable Hugging Face image classification on scraped photos:

```bash
python analyze_contacts.py \
  --analysis-dir .data/analysis \
  --output-file contacts_analyzed.txt \
  --use-image-classification \
  --hf-image-model-id openai/clip-vit-base-patch32
```

Notes:
- On macOS, the classifier uses Apple Silicon `mps` automatically when available, otherwise CPU.
- `Z-Image` checkpoints on Hugging Face are image-generation models, not image-classification models.

### Invite links (optional)

If `TELEGRAM_GROUP` is an invite link like `https://t.me/+HASH` or `https://t.me/joinchat/HASH`, the script will only join/import it if you set:

```bash
TELEGRAM_JOIN_INVITE=1
```

### Notes / Warnings

- This uses a **user account**, not a bot token. Telegram bots cannot initiate chats with arbitrary users.
- Mass messaging can cause your account to be limited or banned. Use very conservative rate limits and only message users in ways that comply with Telegram's Terms of Service and local laws.

