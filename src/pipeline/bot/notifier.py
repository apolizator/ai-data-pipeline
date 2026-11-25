"""Send alert messages with the Telegram Bot API (used by the scheduler)."""

import httpx

from pipeline.bot.format import truncate
from pipeline.config import Settings


class TelegramNotifier:
    def __init__(self, token: str, chat_id: int, client: httpx.Client | None = None):
        self._token = token
        self.chat_id = chat_id
        self._client = client or httpx.Client(timeout=15)

    def send(self, text: str) -> None:
        response = self._client.post(
            f"https://api.telegram.org/bot{self._token}/sendMessage",
            json={
                "chat_id": self.chat_id,
                "text": truncate(text),
                "disable_web_page_preview": True,
            },
        )
        if not response.is_success:
            # Not raise_for_status(): its message contains the URL, and the URL contains the token.
            try:
                description = response.json().get("description", "")
            except ValueError:
                description = ""
            raise RuntimeError(
                f"Telegram sendMessage failed: HTTP {response.status_code} {description}".strip()
            )


def notifier_from_settings(settings: Settings) -> TelegramNotifier | None:
    if not settings.telegram_bot_token or settings.telegram_alert_chat_id is None:
        return None
    return TelegramNotifier(settings.telegram_bot_token, settings.telegram_alert_chat_id)
