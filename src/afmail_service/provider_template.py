from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .message import _normalize_addresses, _validate_address


@dataclass(frozen=True, slots=True)
class EcomailTemplateMessage:
    """Provider-specific request for Ecomail's /transactional/send-template endpoint."""

    template_id: int
    to: tuple[str, ...]
    subject: str
    variables: dict[str, Any] = field(default_factory=dict)
    reply_to: str | None = None
    sender: str | None = None
    sender_name: str | None = None

    @classmethod
    def create(
        cls,
        *,
        template_id: int,
        to: str | Iterable[str],
        subject: str,
        variables: Mapping[str, Any] | None = None,
        reply_to: str | None = None,
        sender: str | None = None,
        sender_name: str | None = None,
    ) -> EcomailTemplateMessage:
        if isinstance(template_id, bool) or not isinstance(template_id, int) or template_id <= 0:
            raise ValueError("template_id must be a positive integer")
        if not subject.strip():
            raise ValueError("Template email subject cannot be empty")
        if "\r" in subject or "\n" in subject:
            raise ValueError("Template email subject cannot contain newlines")
        recipients = _normalize_addresses(to)
        if not recipients:
            raise ValueError("At least one recipient is required")
        if reply_to:
            _validate_address(reply_to)
        if sender is not None:
            _validate_address(sender)
        if sender_name is not None and ("\r" in sender_name or "\n" in sender_name):
            raise ValueError("Sender name cannot contain newlines")
        return cls(
            template_id=template_id,
            to=recipients,
            subject=subject,
            variables=dict(variables or {}),
            reply_to=reply_to,
            sender=sender,
            sender_name=sender_name,
        )
