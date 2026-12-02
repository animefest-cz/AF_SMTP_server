from __future__ import annotations

import base64
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Iterable, Mapping


FORBIDDEN_CUSTOM_HEADERS = {
    "bcc", "cc", "content-type", "date", "from", "message-id",
    "mime-version", "reply-to", "return-path", "sender", "subject", "to",
}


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

    @classmethod
    def from_file(cls, path: str | Path, *, mime_type: str) -> MailAttachment:
        file_path = Path(path)
        return cls.from_bytes(
            name=file_path.name,
            mime_type=mime_type,
            content=file_path.read_bytes(),
        )


@dataclass(frozen=True, slots=True)
class MailMessage:
    to: tuple[str, ...]
    subject: str
    html_body: str
    text_body: str = ""
    cc: tuple[str, ...] = field(default_factory=tuple)
    bcc: tuple[str, ...] = field(default_factory=tuple)
    reply_to: str | None = None
    recipient_names: dict[str, str] = field(default_factory=dict)
    attachments: tuple[MailAttachment, ...] = field(default_factory=tuple)
    headers: dict[str, str] = field(default_factory=dict)

    @classmethod
    def create(
        cls,
        *,
        to: str | Iterable[str],
        subject: str,
        html_body: str,
        text_body: str = "",
        cc: str | Iterable[str] | None = None,
        bcc: str | Iterable[str] | None = None,
        reply_to: str | None = None,
        recipient_names: Mapping[str, str] | None = None,
        attachments: Iterable[MailAttachment] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> MailMessage:
        recipients = _normalize_addresses(to)
        cc_recipients = _normalize_addresses(cc)
        bcc_recipients = _normalize_addresses(bcc)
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

        names = _validate_recipient_names(recipient_names or {}, recipients)
        validated_attachments = tuple(attachments or ())
        if not all(isinstance(item, MailAttachment) for item in validated_attachments):
            raise TypeError("attachments must contain MailAttachment instances")

        return cls(
            to=recipients,
            cc=cc_recipients,
            bcc=bcc_recipients,
            reply_to=reply_to,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            recipient_names=names,
            attachments=validated_attachments,
            headers=_validate_headers(headers or {}),
        )

    def as_email_message(self, sender: str) -> EmailMessage:
        message = EmailMessage()
        message["From"] = sender
        message["To"] = ", ".join(self.to)
        message["Subject"] = self.subject
        if self.cc:
            message["Cc"] = ", ".join(self.cc)
        if self.bcc:
            message["Bcc"] = ", ".join(self.bcc)
        if self.reply_to:
            message["Reply-To"] = self.reply_to
        for name, value in self.headers.items():
            message[name] = value
        message.set_content(self.text_body or "This message contains an HTML version.")
        if self.html_body:
            message.add_alternative(self.html_body, subtype="html")
        return message


def _validate_recipient_names(names: Mapping[str, str], recipients: tuple[str, ...]) -> dict[str, str]:
    validated: dict[str, str] = {}
    allowed = set(recipients)
    for address, name in names.items():
        if address not in allowed:
            raise ValueError(f"Recipient name supplied for unknown address: {address!r}")
        if not isinstance(name, str):
            raise TypeError("Recipient names must be strings")
        if "\r" in name or "\n" in name:
            raise ValueError("Recipient names cannot contain newlines")
        validated[address] = name.strip()
    return validated


def _validate_headers(headers: Mapping[str, str]) -> dict[str, str]:
    validated: dict[str, str] = {}
    for name, value in headers.items():
        if not isinstance(name, str) or not isinstance(value, str):
            raise ValueError("Header names and values must be strings")
        normalized_name = name.strip()
        if not normalized_name or ":" in normalized_name or "\r" in normalized_name or "\n" in normalized_name:
            raise ValueError(f"Invalid header name: {name!r}")
        if normalized_name.lower() in FORBIDDEN_CUSTOM_HEADERS:
            raise ValueError(f"Template cannot override header {normalized_name!r}")
        if "\r" in value or "\n" in value:
            raise ValueError(f"Header {normalized_name!r} cannot contain newlines")
        validated[normalized_name] = value
    return validated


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
