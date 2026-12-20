import html
import logging
import os
from typing import Optional
import httpx

from app.core.config import settings

logger = logging.getLogger("forex_ai.telegram")


class TelegramNotifier:
    """
    Lightweight async Telegram Bot API dispatcher.
    Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from settings/env.
    """

    @staticmethod
    def is_configured() -> bool:
        token = (settings.TELEGRAM_BOT_TOKEN or os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
        chat_id = (settings.TELEGRAM_CHAT_ID or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
        return bool(token and chat_id)

    @classmethod
    async def send_html(cls, html_text: str) -> bool:
        """Sends a pre-formatted HTML message to all configured Telegram chat IDs."""
        token = (settings.TELEGRAM_BOT_TOKEN or os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
        chat_ids_raw = (settings.TELEGRAM_CHAT_ID or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
        if not token or not chat_ids_raw:
            logger.debug("Telegram Bot not configured (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID missing).")
            return False

        chat_ids = [cid.strip() for cid in chat_ids_raw.split(",") if cid.strip()]
        url = f"https://api.telegram.org/bot{token}/sendMessage"

        sent_any = False
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                for cid in chat_ids:
                    resp = await client.post(
                        url,
                        json={
                            "chat_id": cid,
                            "text": html_text,
                            "parse_mode": "HTML",
                            "disable_web_page_preview": True,
                        },
                    )
                    if resp.status_code == 200:
                        sent_any = True
                        logger.info("Telegram alert delivered to chat_id=%s", cid)
                    else:
                        logger.warning(
                            "Telegram API returned %s for chat_id=%s: %s",
                            resp.status_code,
                            cid,
                            resp.text,
                        )
        except Exception as e:
            logger.warning("Failed to send Telegram notification: %s", e)

        return sent_any

    @classmethod
    async def send_message(cls, title: str, body: str) -> bool:
        text = f"<b>{html.escape(title)}</b>\n{html.escape(body)}"
        return await cls.send_html(text)
