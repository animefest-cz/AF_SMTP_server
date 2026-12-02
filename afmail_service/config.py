from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from .exceptions import MailConfigurationError

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class MailConfig:
    api_key: str
    sender: str
    sender_name: str
    reply_to: str | None

    timeout_seconds: float = 10.0
    retry_attempts: int = 3
    retry_delay_seconds: float = 2.0

    click_tracking: bool = False
    open_tracking: bool = False

    api_url: str = (
        "https://api2.ecomailapp.cz/"
        "transactional/send-message"
    )
    template_api_url: str = (
        "https://api2.ecomailapp.cz/"
        "transactional/send-template"
    )

    @classmethod
    def from_env(cls) -> MailConfig:
        required = {
            name: os.getenv(name, "").strip()
            for name in (
                "ECOMAIL_API_KEY",
                "EMAIL_FROM",
            )
        }
        missing = [
            name for name, value in required.items() if not value
        ]

        if missing:
            raise MailConfigurationError(
                "Missing required environment "
                f"variable(s): {', '.join(missing)}"
            )

        config = cls(
            api_key=required["ECOMAIL_API_KEY"],
            sender=required["EMAIL_FROM"],
            sender_name=os.getenv(
                "EMAIL_FROM_NAME",
                "",
            ).strip(),
            reply_to=_optional_env(
                "EMAIL_REPLY_TO"
            ),
            timeout_seconds=_read_float(
                "EMAIL_TIMEOUT_SECONDS",
                default=10.0,
                minimum=0.1,
            ),
            retry_attempts=_read_int(
                "EMAIL_RETRY_ATTEMPTS",
                default=3,
                minimum=1,
                maximum=20,
            ),
            retry_delay_seconds=_read_float(
                "EMAIL_RETRY_DELAY_SECONDS",
                default=2.0,
                minimum=0.0,
            ),
            click_tracking=_read_bool(
                "EMAIL_CLICK_TRACKING",
                default=False,
            ),
            open_tracking=_read_bool(
                "EMAIL_OPEN_TRACKING",
                default=False,
            ),
        )

        config.validate()

        logger.debug(
            "Mail configuration loaded from environment (sender=%s, "
            "timeout=%ss, retry_attempts=%d)",
            config.sender,
            config.timeout_seconds,
            config.retry_attempts,
        )

        return config

    def validate(self) -> None:
        if "@" not in self.sender:
            raise MailConfigurationError(
                "EMAIL_FROM does not appear "
                "to be a valid email address"
            )

        if (
            self.reply_to
            and "@" not in self.reply_to
        ):
            raise MailConfigurationError(
                "EMAIL_REPLY_TO does not appear "
                "to be a valid email address"
            )


def _optional_env(
    name: str,
) -> str | None:
    value = os.getenv(name, "").strip()

    return value or None


def _read_int(
    name: str,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    raw = os.getenv(name)

    if raw is None or not raw.strip():
        return default

    try:
        value = int(raw)
    except ValueError as exc:
        raise MailConfigurationError(
            f"{name} must be an integer"
        ) from exc

    if not minimum <= value <= maximum:
        raise MailConfigurationError(
            f"{name} must be between "
            f"{minimum} and {maximum}"
        )

    return value


def _read_float(
    name: str,
    *,
    default: float,
    minimum: float,
) -> float:
    raw = os.getenv(name)

    if raw is None or not raw.strip():
        return default

    try:
        value = float(raw)
    except ValueError as exc:
        raise MailConfigurationError(
            f"{name} must be a number"
        ) from exc

    if value < minimum:
        raise MailConfigurationError(
            f"{name} must be at least {minimum}"
        )

    return value


def _read_bool(
    name: str,
    *,
    default: bool,
) -> bool:
    raw = os.getenv(name)

    if raw is None:
        return default

    normalized = raw.strip().lower()

    if normalized in {
        "1",
        "true",
        "yes",
        "on",
    }:
        return True

    if normalized in {
        "0",
        "false",
        "no",
        "off",
    }:
        return False

    raise MailConfigurationError(
        f"{name} must be true or false"
    )