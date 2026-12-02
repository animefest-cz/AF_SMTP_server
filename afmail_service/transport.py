from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from .config import MailConfig
from .exceptions import MailConnectionError, MailDeliveryError, MailError, MailRateLimitError
from .message import MailMessage
from .provider_template import EcomailTemplateMessage

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    message_id: str | int | None
    accepted_recipients: int
    rejected_recipients: int


class EcomailTransport:
    def __init__(
        self,
        config: MailConfig,
        *,
        opener: Any = urllib.request.urlopen,
    ) -> None:
        self._config = config
        self._opener = opener
        self._headers = {
            "key": config.api_key,
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
            "User-Agent": "standalone-mail/1.0",
        }

    def send(self, message: MailMessage) -> DeliveryResult:
        return self._post(self._config.api_url, self._build_message_payload(message))

    def send_template(self, message: EcomailTemplateMessage) -> DeliveryResult:
        return self._post(self._config.template_api_url, self._build_template_payload(message))

    def _post(self, endpoint: str, payload: dict[str, Any]) -> DeliveryResult:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        logger.debug("POST %s (%d bytes)", endpoint, len(body))
        request = urllib.request.Request(
            endpoint,
            data=body,
            method="POST",
            headers=self._headers,
        )
        try:
            with self._opener(request, timeout=self._config.timeout_seconds) as response:
                response_body = response.read()
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            reason = getattr(exc, "reason", None) or exc
            raise MailConnectionError(f"Unable to connect to Ecomail API: {reason}") from exc

        try:
            data = json.loads(response_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MailDeliveryError("Ecomail returned an invalid JSON response", detail=repr(exc)) from exc
        return self._parse_response(data)

    def _base_fields(self, *, subject: str, reply_to: str | None) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "subject": subject,
            "from_name": self._config.sender_name,
            "from_email": self._config.sender,
            "options": {
                "click_tracking": self._config.click_tracking,
                "open_tracking": self._config.open_tracking,
            },
        }
        actual_reply_to = reply_to or self._config.reply_to
        if actual_reply_to:
            fields["reply_to"] = actual_reply_to
        return fields

    def _build_message_payload(self, message: MailMessage) -> dict[str, Any]:
        if len(message.cc) > 1 or len(message.bcc) > 1:
            raise MailDeliveryError(
                "Ecomail send-message accepts one cc and one bcc value per primary recipient "
                f"(got {len(message.cc)} cc and {len(message.bcc)} bcc)"
            )
        cc = message.cc[0] if message.cc else None
        bcc = message.bcc[0] if message.bcc else None
        recipients: list[dict[str, str]] = []
        for recipient in message.to:
            item = {"email": recipient}
            name = message.recipient_names.get(recipient)
            if name:
                item["name"] = name
            if cc:
                item["cc"] = cc
            if bcc:
                item["bcc"] = bcc
            recipients.append(item)

        body = self._base_fields(subject=message.subject, reply_to=message.reply_to)
        body.update({"text": message.text_body, "html": message.html_body, "to": recipients})
        if message.attachments:
            body["attachments"] = [
                {"type": item.mime_type, "name": item.name, "content": item.content_base64}
                for item in message.attachments
            ]
        if message.headers:
            logger.debug("Custom MailMessage headers are not sent by EcomailTransport")
        return {"message": body}

    def _build_template_payload(self, message: EcomailTemplateMessage) -> dict[str, Any]:
        recipients = []
        for recipient in message.to:
            item = {"email": recipient}
            name = message.recipient_names.get(recipient)
            if name:
                item["name"] = name
            recipients.append(item)

        body = self._base_fields(subject=message.subject, reply_to=message.reply_to)
        body.update(
            {
                "template_id": message.template_id,
                "to": recipients,
                "global_merge_vars": [
                    {"name": name, "content": value}
                    for name, value in message.variables.items()
                ],
            }
        )
        return {"message": body}

    @staticmethod
    def _parse_response(data: Any) -> DeliveryResult:
        if not isinstance(data, dict):
            raise MailDeliveryError("Unexpected Ecomail API response")
        results = data.get("results")
        if not isinstance(results, dict):
            raise MailDeliveryError("Ecomail response does not contain results")
        accepted = results.get("total_accepted_recipients", 0)
        rejected = results.get("total_rejected_recipients", 0)
        accepted = accepted if isinstance(accepted, int) and not isinstance(accepted, bool) else 0
        rejected = rejected if isinstance(rejected, int) and not isinstance(rejected, bool) else 0
        if accepted <= 0:
            raise MailDeliveryError(
                f"Ecomail did not accept any recipients ({rejected} rejected)",
                detail=f"accepted={accepted} rejected={rejected}",
            )
        return DeliveryResult(results.get("id"), accepted, rejected)

    @staticmethod
    def _http_error(exc: urllib.error.HTTPError) -> MailError:
        if exc.code == 429:
            raw = exc.headers.get("Retry-After")
            try:
                retry_after = float(raw) if raw else None
            except ValueError:
                retry_after = None
            return MailRateLimitError("Ecomail API rate limit exceeded", retry_after)
        if 500 <= exc.code <= 599:
            return MailConnectionError(f"Ecomail server error: HTTP {exc.code}", status_code=exc.code)
        try:
            response_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            response_body = ""
        detail = _safe_error_detail(response_body)
        if exc.code in {401, 403}:
            return MailDeliveryError(
                f"Ecomail rejected the API key or sender configuration (HTTP {exc.code})"
                + (f": {detail}" if detail else ""),
                status_code=exc.code,
                detail=detail or None,
            )
        return MailDeliveryError(
            f"Ecomail rejected the message: HTTP {exc.code}" + (f": {detail}" if detail else ""),
            status_code=exc.code,
            detail=detail or None,
        )


def _safe_error_detail(response_body: str) -> str:
    if not response_body:
        return ""
    try:
        parsed = json.loads(response_body)
    except json.JSONDecodeError:
        return response_body[:500]
    if isinstance(parsed, dict):
        for key in ("message", "error", "errors"):
            if key in parsed:
                return str(parsed[key])[:500]
    return str(parsed)[:500]
