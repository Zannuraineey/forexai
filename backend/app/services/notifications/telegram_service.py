import html
import logging
import os
from typing import Any, Dict, Optional
import httpx

from app.core.config import settings

logger = logging.getLogger("forex_ai.telegram")


class TelegramNotifier:
    """
    Lightweight async Telegram Bot API dispatcher.
    Supports optional Forum Topic routing via TELEGRAM_RBP_THREAD_ID
    and TELEGRAM_PROFILE_THREAD_ID using the same bot & group chat ID.
    """

    @staticmethod
    def is_configured() -> bool:
        token = (settings.TELEGRAM_BOT_TOKEN or os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
        chat_id = (settings.TELEGRAM_CHAT_ID or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
        return bool(token and chat_id)

    @staticmethod
    def _parse_thread_id(val: str) -> Optional[int]:
        clean = (val or "").strip()
        if clean.isdigit():
            return int(clean)
        return None

    @classmethod
    def get_rbp_thread_id(cls) -> Optional[int]:
        return cls._parse_thread_id(
            settings.TELEGRAM_RBP_THREAD_ID or os.environ.get("TELEGRAM_RBP_THREAD_ID", "")
        )

    @classmethod
    def get_profile_thread_id(cls) -> Optional[int]:
        return cls._parse_thread_id(
            settings.TELEGRAM_PROFILE_THREAD_ID or os.environ.get("TELEGRAM_PROFILE_THREAD_ID", "")
        )

    @classmethod
    async def send_html(cls, html_text: str, thread_id: Optional[int] = None) -> bool:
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
                    payload: Dict[str, Any] = {
                        "chat_id": cid,
                        "text": html_text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    }
                    # Forum topics only apply to group/supergroup chats (negative IDs like -100...)
                    if thread_id is not None and cid.startswith("-"):
                        payload["message_thread_id"] = thread_id

                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        sent_any = True
                        logger.info("Telegram alert delivered to chat_id=%s (thread=%s)", cid, thread_id)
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
    async def send_message(cls, title: str, body: str, thread_id: Optional[int] = None) -> bool:
        text = f"<b>{html.escape(title)}</b>\n{html.escape(body)}"
        return await cls.send_html(text, thread_id=thread_id)
