import argparse
import asyncio
import os

from contact_texter import send_text_to_contacts


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Send a message to contacts listed in a text file.",
    )
    parser.add_argument(
        "--contacts-file",
        default="contacts.txt",
        help="Path to contacts file (one contact per line).",
    )
    parser.add_argument(
        "--text",
        required=True,
        help="Message text to send to each contact.",
    )
    parser.add_argument(
        "--rate-limit-seconds",
        type=float,
        default=None,
        help="Optional override for delay between sends.",
    )
    parser.add_argument(
        "--max-users",
        type=int,
        default=None,
        help="Optional cap on number of messages to send.",
    )
    parser.add_argument(
        "--group-link",
        default=os.getenv("TELEGRAM_GROUP_TO_ADD", None),
        help="Optional target group username/link used for add-to-group flow when TELEGRAM_ADD=1 (default: TELEGRAM_GROUP_TO_ADD).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    asyncio.run(
        send_text_to_contacts(
            contacts_file=args.contacts_file,
            text=args.text,
            rate_limit_seconds=args.rate_limit_seconds,
            max_users=args.max_users,
            group_link=args.group_link,
        )
    )


if __name__ == "__main__":
    main()
