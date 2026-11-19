"""Telegram front end for the owner's full agent (tools, memory, skills).

Only TELEGRAM_OWNER_ID gets answers; everyone else is ignored. The bot token alone grants
nothing, since anyone can message a bot but only the owner's numeric user ID passes the
filter. With TELEGRAM_OWNER_ID unset the bot fails closed (only /id works, so you can
find your ID).

Run:  python -m shelby.telegram_bot
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
from io import BytesIO
from pathlib import Path

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from .agent import ShelbyAgent
from .tools.voice import synthesise_mp3, transcribe

log = logging.getLogger(__name__)

MAX_MESSAGE = 4096          # Telegram's per-message limit
MAX_HISTORY = 40            # messages kept per session; fit_to_budget trims by tokens too
MAX_IMAGE_BYTES = 5 * 1024 * 1024

agent: ShelbyAgent | None = None
history: list[dict] = []    # one owner, one conversation


def owner_filter() -> filters.BaseFilter:
    owner = os.getenv("TELEGRAM_OWNER_ID", "").strip()
    # user_id=[] would match everyone, so an unset or invalid ID must match no one.
    return filters.User(user_id=int(owner)) if owner.isdigit() else filters.User(user_id=-1)


async def cmd_id(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    """Open to anyone: it only tells people their own ID."""
    await update.message.reply_text(f"Your Telegram user ID is {update.effective_user.id}")


async def cmd_start(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Shelby here. Text me, send a voice note (I answer in audio), or send a photo.\n"
        "/clear starts a fresh conversation."
    )


async def cmd_clear(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    history.clear()
    await update.message.reply_text("Conversation cleared. Saved memory is untouched.")


async def converse(update: Update, content, voice_reply: bool = False) -> None:
    """Add the owner's turn, run the agent, and send back its reply and any files."""
    msg = update.message
    history.append({"role": "user", "content": content})
    del history[:-MAX_HISTORY]
    while history and history[0]["role"] != "user":  # a window must start on a user turn
        history.pop(0)

    await msg.chat.send_action(ChatAction.TYPING)
    files: list[str] = []
    try:
        # The agent is synchronous; run it off the event loop.
        reply, _ = await asyncio.to_thread(agent.chat_with_usage, list(history), collect_files=files)
    except Exception as exc:
        log.exception("Agent failed")
        history.pop()  # don't keep the turn that failed
        await msg.reply_text(f"Something went wrong: {type(exc).__name__}")
        return
    history.append({"role": "assistant", "content": reply})

    audio = None
    if voice_reply:
        audio, err = await asyncio.to_thread(synthesise_mp3, reply)
        if err:
            log.warning("TTS failed, replying in text: %s", err)
    if audio:
        await msg.reply_audio(BytesIO(audio), filename="shelby.mp3")
    else:
        for i in range(0, len(reply), MAX_MESSAGE):
            await msg.reply_text(reply[i : i + MAX_MESSAGE])

    for path in files:
        try:
            with open(path, "rb") as fh:
                await msg.reply_document(fh, filename=Path(path).name)
        except Exception as exc:
            log.error("Could not send %s: %s", path, exc)
            await msg.reply_text(f"Couldn't send {Path(path).name}.")


async def on_text(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    await converse(update, update.message.text)


async def on_voice(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    raw = bytes(await (await update.message.voice.get_file()).download_as_bytearray())
    text, err = await asyncio.to_thread(transcribe, raw, "audio/ogg")
    if not text:
        await update.message.reply_text(f"Couldn't transcribe that: {err}")
        return
    await converse(update, text, voice_reply=True)


async def on_photo(update: Update, _: ContextTypes.DEFAULT_TYPE) -> None:
    photo = update.message.photo[-1]  # the largest size
    if (photo.file_size or 0) > MAX_IMAGE_BYTES:
        await update.message.reply_text("That image is over the 5 MB limit.")
        return
    raw = bytes(await (await photo.get_file()).download_as_bytearray())
    await converse(update, [
        # Telegram re-encodes photos as JPEG.
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.b64encode(raw).decode()}},
        {"type": "text", "text": (update.message.caption or "").strip() or "What do you see in this image?"},
    ])


def build_app() -> Application:
    global agent
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set.")
    if not os.getenv("TELEGRAM_OWNER_ID", "").strip().isdigit():
        log.warning("TELEGRAM_OWNER_ID is not set: the bot will ignore everyone. Send /id to find yours.")
    agent = ShelbyAgent()

    owner = owner_filter()
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("start", cmd_start, filters=owner))
    app.add_handler(CommandHandler("clear", cmd_clear, filters=owner))
    app.add_handler(MessageHandler(owner & filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(MessageHandler(owner & filters.VOICE, on_voice))
    app.add_handler(MessageHandler(owner & filters.PHOTO, on_photo))
    return app


if __name__ == "__main__":
    logging.basicConfig(format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines print the bot token in every URL
    build_app().run_polling(drop_pending_updates=True)
