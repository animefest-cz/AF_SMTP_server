from __future__ import annotations

import base64
from collections.abc import Iterable
from dataclasses import dataclass, field
from email.utils import parseaddr


@dataclass(frozen=True, slots=True)
class MailAttachment:
    mime_type: str
    name: str
    content_base64: str

    @classmethod
    def from_bytes(cls, *, name: str, mime_type: str, content: bytes) -> MailAttachment:
        if not name.strip():
            raise ValueError("Attachment name cannot be empty")
        if "/" not in mime_type:
            raise ValueError("Attachment MIME type must look like type/subtype")
        return cls(
            mime_type=mime_type.strip(),
            name=name.strip(),
            content_base64=base64.b64encode(content).decode("ascii"),
        )


@dataclass(frozen=True, slots=True)
class MailMessage:
    to: tuple[str, ...]
    subject: str
    html_body: str
    text_body: str = ""
    reply_to: str | None = None
    attachments: tuple[MailAttachment, ...] = field(default_factory=tuple)
    sender: str | None = None
    sender_name: str | None = None

    @classmethod
    def create(
        cls,
        *,
        to: str | Iterable[str],
        subject: str,
        html_body: str,
        text_body: str = "",
        reply_to: str | None = None,
        attachments: Iterable[MailAttachment] | None = None,
        sender: str | None = None,
        sender_name: str | None = None,
    ) -> MailMessage:
        recipients = _normalize_addresses(to)
        if not recipients:
            raise ValueError("At least one recipient is required")
        if not subject.strip():
            raise ValueError("Email subject cannot be empty")
        if "\r" in subject or "\n" in subject:
            raise ValueError("Email subject cannot contain newlines")
        if not html_body and not text_body:
            raise ValueError("Email body cannot be empty")
        if reply_to:
            _validate_address(reply_to)
        _validate_sender(sender, sender_name)

        validated_attachments = tuple(attachments or ())
        if not all(isinstance(item, MailAttachment) for item in validated_attachments):
            raise TypeError("attachments must contain MailAttachment instances")

        return cls(
            to=recipients,
            reply_to=reply_to,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            attachments=validated_attachments,
            sender=sender,
            sender_name=sender_name,
        )


def _validate_sender(sender: str | None, sender_name: str | None) -> None:
    if sender:
        _validate_address(sender)
    if sender_name and ("\r" in sender_name or "\n" in sender_name):
        raise ValueError("Sender name cannot contain newlines")


def _normalize_addresses(addresses: str | Iterable[str] | None) -> tuple[str, ...]:
    if addresses is None:
        return ()
    values = [addresses] if isinstance(addresses, str) else list(addresses)
    normalized: dict[str, None] = {}
    for value in values:
        if not isinstance(value, str):
            raise TypeError("Email addresses must be strings")
        address = value.strip()
        _validate_address(address)
        normalized[address] = None
    return tuple(normalized)


def _validate_address(value: str) -> None:
    _, address = parseaddr(value)
    if not address or "@" not in address:
        raise ValueError(f"Invalid email address: {value!r}")
