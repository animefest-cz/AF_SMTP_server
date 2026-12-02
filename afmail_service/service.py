from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Callable

from .config import MailConfig
from .exceptions import (
    MailConnectionError,
    MailDeliveryError,
    MailRateLimitError,
    MailServiceClosedError,
)
from .message import MailMessage
from .provider_template import EcomailTemplateMessage
from .transport import DeliveryResult, EcomailTransport

logger = logging.getLogger(__name__)


class MailService:
    def __init__(
        self,
        config: MailConfig | None = None,
        *,
        transport: EcomailTransport | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        jitter: Callable[[float, float], float] = random.uniform,
    ) -> None:
        self._config = config or MailConfig.from_env()
        self._transport = transport or EcomailTransport(self._config)
        self._sleeper = sleeper
        self._jitter = jitter
        self._closed = False
        logger.debug(
            "Mail service ready (timeout=%ss, retry_attempts=%d)",
            self._config.timeout_seconds,
            self._config.retry_attempts,
        )

    def send(self, message: MailMessage, *, raise_on_failure: bool = False) -> bool:
        """Send a locally rendered message; return ``True`` if Ecomail accepted it.

        With ``raise_on_failure=False`` delivery/connection failures return
        ``False`` (the reason is logged at ERROR level). Use
        ``raise_on_failure=True`` or ``send_detailed`` to get the exception.
        """
        return self._send_bool(lambda: self.send_detailed(message), raise_on_failure)

    def send_detailed(self, message: MailMessage) -> DeliveryResult:
        """Send a locally rendered message and return the ``DeliveryResult``.

        Raises ``MailDeliveryError`` (rejected, not retried),
        ``MailConnectionError`` (retries exhausted) or ``MailServiceClosedError``.
        """
        return self._execute_with_retry(
            "send-message",
            len(message.to),
            lambda: self._transport.send(message),
        )

    def send_provider_template(
        self,
        message: EcomailTemplateMessage,
        *,
        raise_on_failure: bool = False,
    ) -> bool:
        """Send an Ecomail-hosted template; same failure semantics as ``send``."""
        return self._send_bool(lambda: self.send_provider_template_detailed(message), raise_on_failure)

    def send_provider_template_detailed(
        self,
        message: EcomailTemplateMessage,
    ) -> DeliveryResult:
        """Send an Ecomail-hosted template; same errors as ``send_detailed``."""
        return self._execute_with_retry(
            "send-template",
            len(message.to),
            lambda: self._transport.send_template(message),
        )

    def _send_bool(
        self,
        operation: Callable[[], DeliveryResult],
        raise_on_failure: bool,
    ) -> bool:
        try:
            operation()
            return True
        except (MailDeliveryError, MailConnectionError):
            if raise_on_failure:
                raise
            return False

    def _execute_with_retry(
        self,
        operation_name: str,
        recipient_count: int,
        operation: Callable[[], DeliveryResult],
    ) -> DeliveryResult:
        self._ensure_open()
        max_attempts = self._config.retry_attempts
        last_exception: MailConnectionError | None = None
        for attempt in range(1, max_attempts + 1):
            logger.debug(
                "Sending email via Ecomail %s to %d recipient(s) (attempt %d/%d)",
                operation_name,
                recipient_count,
                attempt,
                max_attempts,
            )
            try:
                result = operation()
            except MailDeliveryError as exc:
                logger.error("Ecomail %s rejected the email: %s", operation_name, exc)
                raise
            except MailConnectionError as exc:
                last_exception = exc
                if attempt >= max_attempts:
                    break
                delay = (
                    exc.retry_after
                    if isinstance(exc, MailRateLimitError) and exc.retry_after is not None
                    else self._retry_delay(attempt)
                )
                logger.warning(
                    "Ecomail %s attempt %d/%d failed (%s); retrying in %.2f seconds",
                    operation_name,
                    attempt,
                    max_attempts,
                    exc,
                    delay,
                    exc_info=logger.isEnabledFor(logging.DEBUG),
                )
                self._sleeper(delay)
            else:
                logger.info(
                    "Email accepted by Ecomail %s: %d accepted, %d rejected recipient(s)",
                    operation_name,
                    result.accepted_recipients,
                    result.rejected_recipients,
                    extra={
                        "mail_message_id": result.message_id,
                        "mail_accepted_count": result.accepted_recipients,
                        "mail_rejected_count": result.rejected_recipients,
                        "mail_attempt": attempt,
                    },
                )
                if result.rejected_recipients:
                    logger.warning(
                        "Ecomail %s rejected %d of %d recipient(s)",
                        operation_name,
                        result.rejected_recipients,
                        result.accepted_recipients + result.rejected_recipients,
                    )
                return result
        logger.error(
            "Ecomail %s failed after %d attempt(s): %s",
            operation_name,
            max_attempts,
            last_exception,
        )
        raise MailConnectionError(
            f"Ecomail API could not be reached after {max_attempts} attempt(s): {last_exception}",
            status_code=last_exception.status_code,
            attempts=max_attempts,
        ) from last_exception

    async def send_async(self, message: MailMessage, *, raise_on_failure: bool = False) -> bool:
        return await asyncio.to_thread(self.send, message, raise_on_failure=raise_on_failure)

    async def send_detailed_async(self, message: MailMessage) -> DeliveryResult:
        return await asyncio.to_thread(self.send_detailed, message)

    async def send_provider_template_async(
        self,
        message: EcomailTemplateMessage,
        *,
        raise_on_failure: bool = False,
    ) -> bool:
        return await asyncio.to_thread(
            self.send_provider_template,
            message,
            raise_on_failure=raise_on_failure,
        )

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            logger.debug("Mail service closed")

    def _retry_delay(self, attempt: int) -> float:
        delay = self._config.retry_delay_seconds * (2 ** (attempt - 1))
        return delay + self._jitter(0.0, delay * 0.2)

    def _ensure_open(self) -> None:
        if self._closed:
            raise MailServiceClosedError("Mail service is closed")

    def __enter__(self) -> MailService:
        self._ensure_open()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    async def __aenter__(self) -> MailService:
        self._ensure_open()
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        self.close()
