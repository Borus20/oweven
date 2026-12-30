import argparse
import asyncio
import logging
import os
import sys

from aiogram import Bot
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.utils.token import TokenValidationError

from . import __version__
from .bot import run
from .store import Store


def main() -> None:
    parser = argparse.ArgumentParser(prog="oweven", description="Telegram bot for shared expenses")
    parser.add_argument("--db", default=os.environ.get("OWEVEN_DB", "oweven.db"), help="database file (oweven.db)")
    parser.add_argument("--api", default=os.environ.get("OWEVEN_API"), help="address of your own Bot API server")
    parser.add_argument("--version", action="version", version=__version__)
    options = parser.parse_args()
    token = os.environ.get("OWEVEN_TOKEN")
    if not token:
        sys.exit("Put the token from @BotFather into the environment variable OWEVEN_TOKEN.")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    session = AiohttpSession(api=TelegramAPIServer.from_base(options.api)) if options.api else None
    try:
        bot = Bot(token, session=session)
    except TokenValidationError:
        sys.exit("OWEVEN_TOKEN does not look like a token from @BotFather.")
    try:
        asyncio.run(run(bot, Store(options.db)))
    except TelegramUnauthorizedError:
        sys.exit("Telegram does not know this token. Ask @BotFather for the current one.")


if __name__ == "__main__":
    main()
