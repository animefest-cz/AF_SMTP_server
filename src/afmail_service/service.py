from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Callable

from .config import MailConfig
from .exceptions import MailConnectionError, MailDeliveryError, MailRateLimitError
from .message import MailMessage
from .provider_template import EcomailTemplateMessage
from .transport import DeliveryResult, EcomailTransport

logger = logging.getLogger(__name__)


class MailService:
    """Sends messages through Ecomail, retrying temporary connection failures.

    Raises ``MailDeliveryError`` (rejected, not retried) or
    ``MailConnectionError`` (retries exhausted, or a timeout that is not retried
    because the message may already have been accepted).
    """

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

    @property
    def config(self) -> MailConfig:
        return self._config

    def send_detailed(self, message: MailMessage) -> DeliveryResult:
        return self._execute_with_retry(
            "send-message",
            len(message.to),
            lambda: self._transport.send(message),
        )

    def send_provider_template_detailed(
        self,
        message: EcomailTemplateMessage,
    ) -> DeliveryResult:
        return self._execute_with_retry(
            "send-template",
            len(message.to),
            lambda: self._transport.send_template(message),
        )

    async def send_detailed_async(self, message: MailMessage) -> DeliveryResult:
        return await asyncio.to_thread(self.send_detailed, message)

    async def send_provider_template_detailed_async(
        self,
        message: EcomailTemplateMessage,
    ) -> DeliveryResult:
        return await asyncio.to_thread(self.send_provider_template_detailed, message)

    def _execute_with_retry(
        self,
        operation_name: str,
        recipient_count: int,
        operation: Callable[[], DeliveryResult],
    ) -> DeliveryResult:
        max_attempts = self._config.retry_attempts
        last_exception: MailConnectionError | None = None
        attempt = 0
        while attempt < max_attempts:
            attempt += 1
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
                if attempt >= max_attempts or not exc.retryable:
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
            attempt,
            last_exception,
        )
        raise MailConnectionError(
            f"Ecomail API could not be reached after {attempt} attempt(s): {last_exception}",
            status_code=last_exception.status_code,
            attempts=attempt,
        ) from last_exception

    def _retry_delay(self, attempt: int) -> float:
        delay = self._config.retry_delay_seconds * (2 ** (attempt - 1))
        return delay + self._jitter(0.0, delay * 0.2)
