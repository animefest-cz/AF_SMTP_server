from __future__ import annotations

import os
from dataclasses import dataclass

from .exceptions import MailConfigurationError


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

    # Domains (besides EMAIL_FROM's) that a message's From header may use; "*" allows any.
    allowed_sender_domains: tuple[str, ...] = ()

    api_url: str = "https://api2.ecomailapp.cz/transactional/send-message"
    template_api_url: str = "https://api2.ecomailapp.cz/transactional/send-template"

    @classmethod
    def from_env(cls) -> MailConfig:
        api_key = os.getenv("ECOMAIL_API_KEY", "").strip()
        sender = os.getenv("EMAIL_FROM", "").strip()
        missing = [
            name
            for name, value in (("ECOMAIL_API_KEY", api_key), ("EMAIL_FROM", sender))
            if not value
        ]
        if missing:
            raise MailConfigurationError(
                f"Missing required environment variable(s): {', '.join(missing)}"
            )

        config = cls(
            api_key=api_key,
            sender=sender,
            sender_name=os.getenv("EMAIL_FROM_NAME", "").strip(),
            reply_to=os.getenv("EMAIL_REPLY_TO", "").strip() or None,
            timeout_seconds=read_float("EMAIL_TIMEOUT_SECONDS", default=10.0, minimum=0.1),
            retry_attempts=read_int(
                "EMAIL_RETRY_ATTEMPTS", default=3, minimum=1, maximum=20
            ),
            retry_delay_seconds=read_float(
                "EMAIL_RETRY_DELAY_SECONDS", default=2.0, minimum=0.0
            ),
            click_tracking=read_bool("EMAIL_CLICK_TRACKING", default=False),
            open_tracking=read_bool("EMAIL_OPEN_TRACKING", default=False),
            allowed_sender_domains=tuple(
                domain.strip().lower()
                for domain in os.getenv("EMAIL_ALLOWED_FROM_DOMAINS", "").split(",")
                if domain.strip()
            ),
        )
        config.validate()
        return config

    def validate(self) -> None:
        if "@" not in self.sender:
            raise MailConfigurationError(
                "EMAIL_FROM does not appear to be a valid email address"
            )
        if self.reply_to and "@" not in self.reply_to:
            raise MailConfigurationError(
                "EMAIL_REPLY_TO does not appear to be a valid email address"
            )

    def allows_sender(self, address: str) -> bool:
        domain = address.rpartition("@")[2].lower()
        allowed = {self.sender.rpartition("@")[2].lower(), *self.allowed_sender_domains}
        return "*" in allowed or domain in allowed


def read_int(name: str, *, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default

    try:
        value = int(raw)
    except ValueError as exc:
        raise MailConfigurationError(f"{name} must be an integer") from exc

    if not minimum <= value <= maximum:
        raise MailConfigurationError(f"{name} must be between {minimum} and {maximum}")
    return value


def read_float(name: str, *, default: float, minimum: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default

    try:
        value = float(raw)
    except ValueError as exc:
        raise MailConfigurationError(f"{name} must be a number") from exc

    if value < minimum:
        raise MailConfigurationError(f"{name} must be at least {minimum}")
    return value


def read_bool(name: str, *, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default

    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise MailConfigurationError(f"{name} must be true or false")