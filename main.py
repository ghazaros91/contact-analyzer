import asyncio

from bot import send_hello_to_group_members


def main() -> None:
    # Tune rate_limit_seconds and max_users if needed
    asyncio.run(send_hello_to_group_members(rate_limit_seconds=5.0, max_users=None))


if __name__ == "__main__":
    main()
