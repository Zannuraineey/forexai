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
    async def send_html_detailed(cls, html_text: str, thread_id: Optional[int] = None) -> Dict[str, Any]:
        """Sends an HTML message and returns delivery status + per-chat Telegram API responses."""
        token = (settings.TELEGRAM_BOT_TOKEN or os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
        chat_ids_raw = (settings.TELEGRAM_CHAT_ID or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
        if not token or not chat_ids_raw:
            return {"ok": False, "error": "TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID missing", "results": []}

        chat_ids = [cid.strip() for cid in chat_ids_raw.split(",") if cid.strip()]
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        results = []
        sent_any = False
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                for raw_cid in chat_ids:
                    # Auto-fix 13-digit supergroup IDs missing leading '-' (e.g. 1005735772047 -> -1005735772047)
                    cid = f"-{raw_cid}" if (raw_cid.isdigit() and raw_cid.startswith("100") and len(raw_cid) >= 12) else raw_cid
                    payload: Dict[str, Any] = {
                        "chat_id": cid,
                        "text": html_text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    }
                    if thread_id is not None and cid.startswith("-"):
                        payload["message_thread_id"] = thread_id
                    resp = await client.post(url, json=payload)
                    if resp.status_code == 200:
                        sent_any = True
                        results.append({"chat_id": cid, "ok": True})
                        logger.info("Telegram alert delivered to chat_id=%s (thread=%s)", cid, thread_id)
                    else:
                        results.append({"chat_id": cid, "ok": False, "status": resp.status_code, "detail": resp.text})
                        logger.warning("Telegram API returned %s for chat_id=%s: %s", resp.status_code, cid, resp.text)
        except Exception as e:
            logger.warning("Failed to send Telegram notification: %s", e)
            return {"ok": False, "error": str(e), "results": results}
        return {"ok": sent_any, "results": results}

    @classmethod
    async def send_html(cls, html_text: str, thread_id: Optional[int] = None) -> bool:
        """Sends a pre-formatted HTML message to all configured Telegram chat IDs."""
        res = await cls.send_html_detailed(html_text, thread_id=thread_id)
        return bool(res.get("ok"))

    @classmethod
    async def send_message(cls, title: str, body: str, thread_id: Optional[int] = None) -> bool:
        text = f"<b>{html.escape(title)}</b>\n{html.escape(body)}"
        return await cls.send_html(text, thread_id=thread_id)
