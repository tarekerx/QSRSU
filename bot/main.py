"""Entry point for the QSRSU Telegram bot."""

import logging

from telegram.error import NetworkError
from telegram.ext import ApplicationBuilder, ContextTypes, MessageHandler, filters
from telegram.request import HTTPXRequest
from bot.config import TELEGRAM_BOT_TOKEN
from bot.handlers import echo_handler
from bot.photo_handler import photo_handler
from db.database import init_db

patient_request = HTTPXRequest(
    connect_timeout=30,
    read_timeout=30,
    write_timeout=30,
    pool_timeout=10,
)


async def report_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Turn a network blip into one warning line instead of a 60-line traceback."""
    if isinstance(context.error, NetworkError):
        logging.warning("network hiccup, polling retries by itself: %s", context.error)
    else:
        logging.error("handler failed", exc_info=context.error)


def main() -> None:
    """Start the bot."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    init_db()

    # One Application, built with the patient timeouts above. Building a second
    # one here silently discarded those timeouts, which is why this lives here.
    application = (
        ApplicationBuilder()
        .token(TELEGRAM_BOT_TOKEN)
        .request(patient_request)
        .get_updates_request(patient_request)
        .build()
    )
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, echo_handler))
    application.add_handler(MessageHandler(filters.PHOTO, photo_handler))
    application.add_error_handler(report_error)
    application.run_polling(bootstrap_retries=-1)


if __name__ == "__main__":
    main()
