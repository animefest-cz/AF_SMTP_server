"""Standalone SMTP server that relays accepted messages through the Ecomail API.

Run with ``python -m afmail_service`` (see the README for the Docker setup).
"""

from __future__ import annotations

import asyncio
import gc
import hmac
import html
import json
import logging
import os
import signal
import smtplib
import ssl
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from email import message_from_bytes, policy
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from aiosmtpd.controller import Controller
from aiosmtpd.smtp import AuthResult, LoginPassword

from .config import MailConfig, read_bool, read_int
from .exceptions import (
    MailConfigurationError,
    MailConnectionError,
    MailDeliveryError,
)
from .logging_config import configure_logging, message_ref
from .message import MailAttachment, MailMessage
from .provider_template import EcomailTemplateMessage
from .service import MailService
from .templates import TemplateError, TemplateLoader, TemplateService

logger = logging.getLogger("afmail_service.smtp_server")

LOCAL_TEMPLATE_HEADER = "X-Template"
ECOMAIL_TEMPLATE_HEADER = "X-Ecomail-Template-Id"
DEFAULT_TEMPLATE_DIR = "email_templates"
AUTH_MAX_FAILURES = 5
AUTH_FAILURE_WINDOW_SECONDS = 60.0
AUTH_REJECTED_STATUSES = {401, 403}
LARGE_MESSAGE_BYTES = 1024 * 1024


@dataclass(frozen=True, slots=True)
class SmtpServerConfig:
    host: str = "0.0.0.0"
    port: int = 2525
    max_message_size: int = 10 * 1024 * 1024
    max_concurrent_sends: int = 10
    shutdown_timeout_seconds: float = 25.0
    auth_username: str | None = None
    auth_password: str | None = None
    allow_anonymous: bool = False
    tls_cert_file: str | None = None
    tls_key_file: str | None = None
    auth_require_tls: bool = False
    hostname: str | None = None
    template_dir: str = DEFAULT_TEMPLATE_DIR

    @classmethod
    def from_env(cls) -> SmtpServerConfig:
        username = _env("SMTP_AUTH_USERNAME")
        password = _env("SMTP_AUTH_PASSWORD")
        cert = _env("SMTP_TLS_CERT_FILE")
        key = _env("SMTP_TLS_KEY_FILE")
        config = cls(
            host=_env("SMTP_HOST") or "0.0.0.0",
            port=read_int("SMTP_PORT", default=2525, minimum=1, maximum=65535),
            max_message_size=read_int(
                "SMTP_MAX_MESSAGE_SIZE",
                default=10 * 1024 * 1024,
                minimum=1024,
                maximum=1024 * 1024 * 1024,
            ),
            max_concurrent_sends=read_int(
                "SMTP_MAX_CONCURRENT_SENDS", default=10, minimum=1, maximum=1000
            ),
            shutdown_timeout_seconds=read_int(
                "SMTP_SHUTDOWN_TIMEOUT", default=25, minimum=0, maximum=600
            ),
            auth_username=username,
            auth_password=password,
            allow_anonymous=read_bool("SMTP_ALLOW_ANONYMOUS", default=False),
            tls_cert_file=cert,
            tls_key_file=key,
            auth_require_tls=read_bool(
                "SMTP_AUTH_REQUIRE_TLS", default=bool(cert and key)
            ),
            hostname=_env("SMTP_HOSTNAME"),
            template_dir=_env("TEMPLATE_DIR") or DEFAULT_TEMPLATE_DIR,
        )
        config.validate()
        return config

    @property
    def auth_enabled(self) -> bool:
        return bool(self.auth_username and self.auth_password)

    @property
    def tls_enabled(self) -> bool:
        return bool(self.tls_cert_file and self.tls_key_file)

    def validate(self) -> None:
        if bool(self.auth_username) != bool(self.auth_password):
            raise MailConfigurationError(
                "SMTP_AUTH_USERNAME and SMTP_AUTH_PASSWORD must be set together"
            )
        if not self.auth_enabled and not self.allow_anonymous:
            raise MailConfigurationError(
                "Refusing to start an unauthenticated SMTP relay: set "
                "SMTP_AUTH_USERNAME and SMTP_AUTH_PASSWORD, or set "
                "SMTP_ALLOW_ANONYMOUS=true if the server is on a trusted network"
            )
        if bool(self.tls_cert_file) != bool(self.tls_key_file):
            raise MailConfigurationError(
                "SMTP_TLS_CERT_FILE and SMTP_TLS_KEY_FILE must be set together"
            )
        if self.auth_require_tls and not self.tls_enabled:
            raise MailConfigurationError(
                "SMTP_AUTH_REQUIRE_TLS needs SMTP_TLS_CERT_FILE and SMTP_TLS_KEY_FILE"
            )


class MessageConversionError(ValueError):
    """The SMTP payload cannot be represented as a ``MailMessage``."""


def convert_message(
    data: bytes,
    recipients: list[str],
    config: MailConfig,
    templates: TemplateService | None = None,
) -> MailMessage | EcomailTemplateMessage:
    """Turn raw RFC 5322 data plus the SMTP envelope into a message to send.

    Without template headers the mail is relayed as written. With
    ``X-Template`` the body is a JSON object of variables for a local template;
    with ``X-Ecomail-Template-Id`` it holds merge variables for an
    Ecomail-hosted template (the ``Subject`` header is used as its subject).

    The envelope recipients become the primary recipients, so Bcc recipients
    are delivered without being exposed. The From header sets the sender
    address and name, and Reply-To the reply address; each falls back to
    ``EMAIL_FROM``, ``EMAIL_FROM_NAME`` and ``EMAIL_REPLY_TO``. The From address
    must be on ``EMAIL_FROM``'s domain or one of ``EMAIL_ALLOWED_FROM_DOMAINS``.
    """
    parsed = message_from_bytes(data, policy=policy.default)
    if not isinstance(parsed, EmailMessage):
        raise MessageConversionError("Unable to parse message")

    subject = " ".join(str(parsed.get("Subject", "")).split())
    html_part = parsed.get_body(preferencelist=("html",))
    text_part = parsed.get_body(preferencelist=("plain",))
    html_body = _part_text(html_part) if html_part is not None and html_part.get_content_type() == "text/html" else ""
    text_body = _part_text(text_part) if text_part is not None and text_part.get_content_type() == "text/plain" else ""

    reply_to = None
    if parsed.get("Reply-To"):
        addresses = parsed["Reply-To"].addresses
        if addresses:
            reply_to = addresses[0].addr_spec

    sender = sender_name = None
    from_addresses = parsed["From"].addresses if parsed.get("From") else ()
    if from_addresses:
        sender = from_addresses[0].addr_spec
        sender_name = from_addresses[0].display_name or None
        if not config.allows_sender(sender):
            raise MessageConversionError(
                f"Sender domain not allowed: {sender.rpartition('@')[2]!r} "
                "(see EMAIL_ALLOWED_FROM_DOMAINS)"
            )
    sender_fields = {"sender": sender, "sender_name": sender_name}

    local_template = _header(parsed, LOCAL_TEMPLATE_HEADER)
    ecomail_template = _header(parsed, ECOMAIL_TEMPLATE_HEADER)
    if local_template and ecomail_template:
        raise MessageConversionError(
            f"Set only one of {LOCAL_TEMPLATE_HEADER} and {ECOMAIL_TEMPLATE_HEADER}"
        )

    if ecomail_template:
        if next(parsed.iter_attachments(), None) is not None:
            raise MessageConversionError(
                "Attachments are not supported with Ecomail-hosted templates"
            )
        try:
            return EcomailTemplateMessage.create(
                template_id=_parse_template_id(ecomail_template),
                to=recipients,
                subject=subject,
                variables=_parse_variables(text_body or html_body),
                reply_to=reply_to,
                **sender_fields,
            )
        except (ValueError, TypeError) as exc:
            raise MessageConversionError(str(exc)) from exc

    attachments = _attachments(parsed)

    try:
        if local_template:
            if templates is None:
                raise MessageConversionError("Local templates are not available")
            return templates.create_message(
                local_template,
                to=recipients,
                variables=_parse_variables(text_body or html_body),
                reply_to=reply_to,
                attachments=attachments,
                **sender_fields,
            )

        if not html_body and text_body:
            escaped = html.escape(text_body).replace("\n", "<br>\n")
            html_body = f"<div>{escaped}</div>"
        return MailMessage.create(
            to=recipients,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            reply_to=reply_to,
            attachments=attachments,
            **sender_fields,
        )
    except (ValueError, TypeError) as exc:
        # TemplateError and variable errors are ValueError subclasses.
        raise MessageConversionError(str(exc)) from exc


def _header(parsed: EmailMessage, name: str) -> str:
    return str(parsed.get(name, "")).strip()


def _parse_template_id(raw: str) -> int:
    try:
        return int(raw)
    except ValueError:
        raise MessageConversionError(f"{ECOMAIL_TEMPLATE_HEADER} must be an integer") from None


def _parse_variables(body: str) -> dict[str, Any]:
    if not body.strip():
        return {}
    try:
        variables = json.loads(body)
    except json.JSONDecodeError as exc:
        raise MessageConversionError(f"Template variables must be a JSON object: {exc}") from None
    except RecursionError:
        raise MessageConversionError("Template variables are nested too deeply") from None
    if not isinstance(variables, dict):
        raise MessageConversionError("Template variables must be a JSON object")
    return variables


def _attachments(parsed: EmailMessage) -> list[MailAttachment]:
    attachments = []
    for index, part in enumerate(parsed.iter_attachments(), start=1):
        payload = part.get_content() if part.get_content_maintype() == "message" else part.get_payload(decode=True)
        if isinstance(payload, EmailMessage):
            payload = payload.as_bytes()
        attachments.append(
            MailAttachment.from_bytes(
                name=part.get_filename() or f"attachment-{index}",
                mime_type=part.get_content_type(),
                content=payload or b"",
            )
        )
    return attachments


def _part_text(part: EmailMessage) -> str:
    try:
        return part.get_content()
    except (LookupError, UnicodeDecodeError):
        payload = part.get_payload(decode=True) or b""
        return payload.decode("utf-8", errors="replace")


class EcomailHandler:
    def __init__(
        self,
        service: MailService,
        templates: TemplateService | None = None,
        max_concurrent: int = 10,
    ) -> None:
        self._service = service
        self._templates = templates
        self._max_concurrent = max_concurrent
        self.in_flight = 0
        self.shutting_down = False
        # Parsing is CPU-bound (GIL) and holds several copies of a message, so run few at once.
        self._parse_slots = asyncio.Semaphore(2)

    async def handle_DATA(self, server: Any, session: Any, envelope: Any) -> str:
        token = message_ref.set(uuid.uuid4().hex[:8])
        started = time.monotonic()
        size = len(envelope.content or b"")
        try:
            if self.shutting_down:
                reply = "451 Server is shutting down, try again later"
            elif self.in_flight >= self._max_concurrent:
                reply = "451 Server busy, try again later"
            else:
                self.in_flight += 1
                try:
                    reply = await self._relay(envelope)
                finally:
                    self.in_flight -= 1
            # Recipient addresses are deliberately not logged, only their count.
            logger.log(
                logging.INFO if reply.startswith("250") else logging.WARNING,
                "Message from %s: %d recipient(s), %d bytes -> %s (%d ms)",
                _client_address(session),
                len(envelope.rcpt_tos),
                size,
                reply[:200],
                (time.monotonic() - started) * 1000,
            )
            return reply
        finally:
            message_ref.reset(token)
            if size > LARGE_MESSAGE_BYTES:
                # Large buffers sit in reference cycles; the allocation-count GC would not free them soon.
                gc.collect()

    async def _relay(self, envelope: Any) -> str:
        data = envelope.original_content or envelope.content
        # The raw bytes are only needed for conversion; don't hold them while sending.
        envelope.content = envelope.original_content = None
        try:
            async with self._parse_slots:
                message = await asyncio.to_thread(
                    convert_message,
                    data,
                    list(envelope.rcpt_tos),
                    self._service.config,
                    self._templates,
                )
        except MessageConversionError as exc:
            logger.warning("Rejected message: %s", exc)
            return "554 Message rejected: " + " ".join(str(exc).split())[:400]
        except Exception:
            logger.exception("Unexpected error parsing message")
            return "451 Internal error, try again later"
        finally:
            del data
        try:
            if isinstance(message, EcomailTemplateMessage):
                logger.info("Relaying via Ecomail-hosted template %d", message.template_id)
                result = await self._service.send_provider_template_detailed_async(message)
            else:
                result = await self._service.send_detailed_async(message)
        except MailConnectionError as exc:
            logger.error("Temporary delivery failure: %s", exc)
            return "451 Temporary failure relaying message, try again later"
        except MailDeliveryError as exc:
            if exc.status_code in AUTH_REJECTED_STATUSES:
                # A server-side setup problem (API key or sender), not a bad message.
                logger.error("Ecomail refused our credentials, check ECOMAIL_API_KEY and EMAIL_FROM: %s", exc)
                return "451 Relay is misconfigured, try again later"
            logger.error("Permanent delivery failure: %s", exc)
            return "554 Message rejected by the email provider"
        except Exception:
            logger.exception("Unexpected error relaying message")
            return "451 Internal error, try again later"
        return f"250 OK queued as {result.message_id}" if result.message_id is not None else "250 OK"


def _client_address(session: Any) -> str:
    peer = getattr(session, "peer", None)
    return str(peer[0]) if isinstance(peer, tuple) else str(peer)


class AuthThrottle:
    """Blocks a client address after too many recent failed logins."""

    def __init__(
        self,
        max_failures: int = AUTH_MAX_FAILURES,
        window_seconds: float = AUTH_FAILURE_WINDOW_SECONDS,
        clock=time.monotonic,
    ) -> None:
        self._max_failures = max_failures
        self._window = window_seconds
        self._clock = clock
        self._failures: dict[str, list[float]] = {}  # shortcut: entries are pruned only when that address reconnects

    def _recent(self, client: str) -> list[float]:
        cutoff = self._clock() - self._window
        recent = [t for t in self._failures.get(client, ()) if t > cutoff]
        if recent:
            self._failures[client] = recent
        else:
            self._failures.pop(client, None)
        return recent

    def blocked(self, client: str) -> bool:
        return len(self._recent(client)) >= self._max_failures

    def record_failure(self, client: str) -> None:
        self._recent(client)
        self._failures.setdefault(client, []).append(self._clock())


def build_authenticator(config: SmtpServerConfig, throttle: AuthThrottle | None = None):
    expected_user = (config.auth_username or "").encode()
    expected_password = (config.auth_password or "").encode()
    throttle = throttle or AuthThrottle()

    def authenticate(server, session, envelope, mechanism, auth_data):
        client = _client_address(session)
        if throttle.blocked(client):
            logger.warning("Too many failed SMTP logins from %s; login refused", client)
            return AuthResult(success=False, handled=False)
        if not isinstance(auth_data, LoginPassword):
            return AuthResult(success=False, handled=False)
        user_ok = hmac.compare_digest(bytes(auth_data.login), expected_user)
        password_ok = hmac.compare_digest(bytes(auth_data.password), expected_password)
        if user_ok and password_ok:
            logger.info("SMTP login succeeded from %s", client)
            return AuthResult(success=True)
        throttle.record_failure(client)
        logger.warning("Failed SMTP login from %s", client)
        return AuthResult(success=False, handled=False)

    return authenticate


def build_controller(
    config: SmtpServerConfig,
    service: MailService,
    templates: TemplateService | None = None,
    handler: EcomailHandler | None = None,
) -> Controller:
    tls_context = None
    if config.tls_enabled:
        tls_context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        tls_context.load_cert_chain(config.tls_cert_file, config.tls_key_file)
    kwargs: dict[str, Any] = {}
    if config.auth_enabled:
        kwargs.update(
            authenticator=build_authenticator(config),
            auth_required=True,
            auth_require_tls=config.auth_require_tls,
        )
    return Controller(
        handler or EcomailHandler(service, templates, config.max_concurrent_sends),
        hostname=config.host,
        port=config.port,
        data_size_limit=config.max_message_size,
        tls_context=tls_context,
        server_hostname=config.hostname,
        ready_timeout=30,
        **kwargs,
    )


def load_templates(directory: str) -> TemplateService:
    path = Path(directory)
    if not path.is_dir():
        # Templates are looked up per message, so the directory may appear later.
        logger.warning("Template directory %s not found; no local templates yet", path)
        return TemplateService(path)
    names = TemplateLoader(path).load_all()
    logger.info("Loaded %d local template(s) from %s", len(names), path)
    return TemplateService(path)


def _env(name: str) -> str | None:
    return os.getenv(name, "").strip() or None


def healthcheck() -> int:
    port = read_int("SMTP_PORT", default=2525, minimum=1, maximum=65535)
    host = probe_host(_env("SMTP_HOST"))
    try:
        with smtplib.SMTP(host, port, timeout=5) as client:
            code, _ = client.noop()
    except (OSError, smtplib.SMTPException):
        return 1
    return 0 if code == 250 else 1


def probe_host(bind_host: str | None) -> str:
    """Address to connect to for a server bound to ``bind_host``."""
    if bind_host in (None, "0.0.0.0"):
        return "127.0.0.1"
    if bind_host == "::":
        return "::1"
    return bind_host


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["--healthcheck"]:
        return healthcheck()
    if args:
        print("usage: python -m afmail_service [--healthcheck]", file=sys.stderr)
        return 2

    try:
        configure_logging()
        mail_config = MailConfig.from_env()
        smtp_config = SmtpServerConfig.from_env()
    except MailConfigurationError as exc:
        logger.error("Configuration error: %s", exc)
        return 2

    try:
        templates = load_templates(smtp_config.template_dir)
    except (TemplateError, OSError) as exc:
        logger.error("Template error: %s", exc)
        return 2

    service = MailService(mail_config)
    handler = EcomailHandler(service, templates, smtp_config.max_concurrent_sends)
    controller = build_controller(smtp_config, service, handler=handler)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    controller.start()
    logger.info(
        "SMTP server listening on %s:%d (auth=%s, starttls=%s, max_size=%d, max_concurrent=%d)",
        smtp_config.host,
        smtp_config.port,
        "required" if smtp_config.auth_enabled else "off",
        "on" if smtp_config.tls_enabled else "off",
        smtp_config.max_message_size,
        smtp_config.max_concurrent_sends,
    )
    logger.info(
        "Relaying as %s via Ecomail (timeout=%ss, attempts=%d)",
        mail_config.sender,
        mail_config.timeout_seconds,
        mail_config.retry_attempts,
    )
    if smtp_config.auth_enabled and not smtp_config.auth_require_tls:
        logger.warning("AUTH credentials may be sent unencrypted; use only on a trusted network or enable STARTTLS")
    try:
        stop.wait()
    finally:
        logger.info("Shutting down")
        handler.shutting_down = True
        deadline = time.monotonic() + smtp_config.shutdown_timeout_seconds
        while handler.in_flight and time.monotonic() < deadline:
            time.sleep(0.1)
        if handler.in_flight:
            logger.warning("Stopping with %d message(s) still being sent", handler.in_flight)
        controller.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
