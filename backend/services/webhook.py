import json
import logging
import threading
from typing import Any, Dict, Optional

import httpx

from database.config import settings

logger = logging.getLogger(__name__)


class WebhookDispatcher:
    """Deliver critical security alerts to a SIEM/webhook endpoint.

    Delivery is best-effort and happens on a daemon thread so a slow endpoint
    never blocks the gateway request. When no URL is configured the alert is
    logged locally instead of pretending it was delivered.
    """

    def __init__(self, webhook_url: Optional[str] = None):
        self.webhook_url = webhook_url or settings.escalation_webhook_url

    def _send(self, payload: Dict[str, Any]) -> None:
        if not self.webhook_url:
            logger.warning(
                "No ESCALATION_WEBHOOK_URL configured; alert not delivered: %s",
                json.dumps(payload),
            )
            return

        try:
            response = httpx.post(
                self.webhook_url,
                json=payload,
                timeout=settings.webhook_timeout_seconds,
            )
            response.raise_for_status()
        except Exception as exc:
            logger.error("Failed to deliver security webhook: %s", exc)

    def dispatch_critical_alert(
        self,
        event_type: str,
        request_id: int,
        user_id: int,
        details: Dict[str, Any],
    ) -> None:
        payload = {
            "alert": "CRITICAL_SECURITY_EVENT",
            "event_type": event_type,
            "request_id": request_id,
            "user_id": user_id,
            "details": details,
        }
        threading.Thread(
            target=self._send,
            args=(payload,),
            daemon=True,
            name="eaisg-webhook",
        ).start()
