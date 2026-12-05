import asyncio
import os
import smtplib
import socket
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parent.parent

try:
    import aiosmtpd
except ImportError:
    aiosmtpd = None

from _support import make_config

from afmail_service.exceptions import (
    MailConfigurationError,
    MailConnectionError,
    MailDeliveryError,
)
from afmail_service.transport import DeliveryResult, EcomailTransport

if aiosmtpd is not None:
    from afmail_service import smtp_server
    from afmail_service.service import MailService
    from afmail_service.templates import TemplateService


class StubTransport:
    def __init__(self, outcome=None):
        self.outcome = outcome or DeliveryResult(7, 1, 0)
        self.messages = []

    def send(self, message):
        self.messages.append(message)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


@unittest.skipIf(aiosmtpd is None, "aiosmtpd is not installed")
class SmtpConfigTests(unittest.TestCase):
    def test_refuses_open_relay_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(MailConfigurationError):
                smtp_server.SmtpServerConfig.from_env()

    def test_anonymous_must_be_explicit(self):
        with mock.patch.dict(os.environ, {"SMTP_ALLOW_ANONYMOUS": "true"}, clear=True):
            config = smtp_server.SmtpServerConfig.from_env()
        self.assertFalse(config.auth_enabled)
        self.assertEqual(config.port, 2525)

    def test_credentials_must_be_paired(self):
        with mock.patch.dict(os.environ, {"SMTP_AUTH_USERNAME": "u"}, clear=True):
            with self.assertRaises(MailConfigurationError):
                smtp_server.SmtpServerConfig.from_env()

    def test_tls_files_must_be_paired(self):
        env = {"SMTP_ALLOW_ANONYMOUS": "1", "SMTP_TLS_CERT_FILE": "cert.pem"}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(MailConfigurationError):
                smtp_server.SmtpServerConfig.from_env()


@unittest.skipIf(aiosmtpd is None, "aiosmtpd is not installed")
class ConvertMessageTests(unittest.TestCase):
    def test_plain_text_gets_html_alternative_and_reply_to(self):
        raw = EmailMessage()
        raw["From"] = "App <app@example.test>"
        raw["To"] = "a@example.test"
        raw["Subject"] = "Hello"
        raw["Reply-To"] = "Support <support@example.test>"
        raw.set_content("Line <1>\nLine 2")

        message = smtp_server.convert_message(raw.as_bytes(), ["a@example.test", "hidden@example.test"])

        self.assertEqual(message.to, ("a@example.test", "hidden@example.test"))
        self.assertEqual(message.reply_to, "support@example.test")
        self.assertEqual((message.sender, message.sender_name), ("app@example.test", "App"))
        self.assertEqual(message.text_body, "Line <1>\nLine 2\n")
        self.assertIn("Line &lt;1&gt;<br>", message.html_body)

    def test_multipart_with_attachment(self):
        raw = EmailMessage()
        raw["Subject"] = "Report"
        raw.set_content("text")
        raw.add_alternative("<b>html</b>", subtype="html")
        raw.add_attachment(b"%PDF", maintype="application", subtype="pdf", filename="r.pdf")

        message = smtp_server.convert_message(raw.as_bytes(), ["a@example.test"])

        self.assertEqual(message.text_body, "text\n")
        self.assertIn("<b>html</b>", message.html_body)
        self.assertEqual(len(message.attachments), 1)
        self.assertEqual(message.attachments[0].name, "r.pdf")
        self.assertEqual(message.attachments[0].mime_type, "application/pdf")

    def test_missing_subject_is_rejected(self):
        raw = EmailMessage()
        raw.set_content("body")
        with self.assertRaises(smtp_server.MessageConversionError):
            smtp_server.convert_message(raw.as_bytes(), ["a@example.test"])


def _template_mail(body, **headers):
    raw = EmailMessage()
    raw["Subject"] = "ignored"
    for name, value in headers.items():
        raw[name.replace("_", "-")] = value
    raw.set_content(body)
    return raw.as_bytes()


@unittest.skipIf(aiosmtpd is None, "aiosmtpd is not installed")
class TemplateConversionTests(unittest.TestCase):
    def setUp(self):
        self.templates = TemplateService(_ROOT / "email_templates")

    def test_sender_headers_reach_provider_payload_in_all_modes(self):
        config = make_config()
        transport = EcomailTransport(config)
        modes = (
            ("plain", "Hello", {}),
            ("local", '{"name":"Eva","test_id":5,"test_date":"2026-11-20"}',
             {"X_Template": "test_email"}),
            ("hosted", '{"first_name":"Eva"}', {"X_Ecomail_Template_Id": "42"}),
        )
        for mode, body, headers in modes:
            for from_header in (None, "Žaneta <app@example.test>", "app@example.test"):
                with self.subTest(mode=mode, from_header=from_header):
                    extra = dict(headers)
                    if from_header is not None:
                        extra["From"] = from_header
                        extra["Reply_To"] = "Help <help@example.test>"
                    data = _template_mail(body, **extra)
                    message = smtp_server.convert_message(data, ["a@example.test"], self.templates)
                    if mode == "hosted":
                        payload = transport._build_template_payload(message)["message"]
                    else:
                        payload = transport._build_message_payload(message)["message"]
                    expected_sender = config.sender if from_header is None else "app@example.test"
                    expected_name = (
                        config.sender_name if from_header is None
                        else "Žaneta" if "Žaneta" in from_header else ""
                    )
                    expected_reply = config.reply_to if from_header is None else "help@example.test"
                    self.assertEqual(payload["from_email"], expected_sender)
                    self.assertEqual(payload["from_name"], expected_name)
                    self.assertEqual(payload["reply_to"], expected_reply)

    def test_invalid_from_headers_are_rejected(self):
        for from_header in (b"not-an-address", b"bad@", b"a@example.test, b@example.test", b""):
            with self.subTest(from_header=from_header):
                data = b"From: " + from_header + b"\r\nSubject: Hi\r\n\r\nbody"
                with self.assertRaises(smtp_server.MessageConversionError):
                    smtp_server.convert_message(data, ["a@example.test"])
        data = b"From: a@example.test\r\nFrom: b@example.test\r\nSubject: Hi\r\n\r\nbody"
        with self.assertRaises(smtp_server.MessageConversionError):
            smtp_server.convert_message(data, ["a@example.test"])

    def test_local_template_is_rendered_from_json_body(self):
        data = _template_mail(
            '{"name": "Eva", "test_id": 5, "test_date": "2026-11-20"}', X_Template="test_email"
        )

        message = smtp_server.convert_message(data, ["a@example.test"], self.templates)

        self.assertEqual(message.subject, "Test email 5")
        self.assertIn("Hello Eva", message.text_body)

    def test_local_template_variable_errors_are_rejected(self):
        data = _template_mail('{"name": "Eva"}', X_Template="test_email")
        with self.assertRaises(smtp_server.MessageConversionError):
            smtp_server.convert_message(data, ["a@example.test"], self.templates)

    def test_unknown_template_and_bad_json_are_rejected(self):
        for data in (
            _template_mail("{}", X_Template="missing"),
            _template_mail("not json", X_Template="test_email"),
            _template_mail("[1]", X_Template="test_email"),
        ):
            with self.assertRaises(smtp_server.MessageConversionError):
                smtp_server.convert_message(data, ["a@example.test"], self.templates)

    def test_ecomail_template_uses_subject_and_variables(self):
        data = _template_mail('{"first_name": "Eva"}', X_Ecomail_Template_Id="42")
        data = data.replace(b"Subject: ignored", b"Subject: Welcome")

        message = smtp_server.convert_message(data, ["a@example.test"])

        self.assertEqual(message.template_id, 42)
        self.assertEqual(message.subject, "Welcome")
        self.assertEqual(message.variables, {"first_name": "Eva"})

    def test_ecomail_template_with_attachment_is_rejected(self):
        raw = EmailMessage()
        raw["Subject"] = "Welcome"
        raw["X-Ecomail-Template-Id"] = "42"
        raw.set_content("{}")
        raw.add_attachment(b"data", maintype="application", subtype="pdf", filename="a.pdf")
        with self.assertRaises(smtp_server.MessageConversionError):
            smtp_server.convert_message(raw.as_bytes(), ["a@example.test"])

    def test_deeply_nested_variables_are_rejected(self):
        body = "[" * 100000 + "]" * 100000
        data = _template_mail(body, X_Template="test_email")
        with self.assertRaises(smtp_server.MessageConversionError):
            smtp_server.convert_message(data, ["a@example.test"], self.templates)

    def test_conflicting_or_invalid_template_headers_are_rejected(self):
        for data in (
            _template_mail("{}", X_Template="test_email", X_Ecomail_Template_Id="1"),
            _template_mail("{}", X_Ecomail_Template_Id="abc"),
        ):
            with self.assertRaises(smtp_server.MessageConversionError):
                smtp_server.convert_message(data, ["a@example.test"], self.templates)


@unittest.skipIf(aiosmtpd is None, "aiosmtpd is not installed")
class SmtpServerTests(unittest.TestCase):
    def start(self, transport, templates=None, **overrides):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        values = {"host": "127.0.0.1", "port": port, "allow_anonymous": True}
        values.update(overrides)
        config = smtp_server.SmtpServerConfig(**values)
        config.validate()
        service = MailService(make_config(), transport=transport)
        controller = smtp_server.build_controller(config, service, templates)
        controller.start()
        self.addCleanup(controller.stop)
        return port

    def send(self, port, *, login=None, rcpts=("a@example.test", "bcc@example.test")):
        raw = EmailMessage()
        raw["From"] = "me@example.test"
        raw["To"] = "a@example.test"
        raw["Subject"] = "Hi"
        raw.set_content("body")
        with smtplib.SMTP("127.0.0.1", port, timeout=10) as client:
            if login:
                client.login(*login)
            client.send_message(raw, to_addrs=list(rcpts))

    def test_relays_message_with_envelope_recipients(self):
        transport = StubTransport()
        port = self.start(transport)

        self.send(port)

        self.assertEqual(len(transport.messages), 1)
        self.assertEqual(transport.messages[0].to, ("a@example.test", "bcc@example.test"))
        self.assertEqual(transport.messages[0].subject, "Hi")

    def test_template_data_sent_over_smtp_is_rendered_by_server(self):
        transport = StubTransport()
        port = self.start(transport, templates=TemplateService(_ROOT / "email_templates"))
        raw = EmailMessage()
        raw["X-Template"] = "test_email"
        raw.set_content('{"name": "Eva", "test_id": 5, "test_date": "2026-11-20"}')
        with self.assertLogs("afmail_service", "INFO") as logs:
            with smtplib.SMTP("127.0.0.1", port, timeout=10) as client:
                client.send_message(raw, from_addr="me@example.test", to_addrs=["a@example.test"])

        self.assertEqual(transport.messages[0].subject, "Test email 5")
        output = "\n".join(logs.output)
        self.assertIn("Rendering local template 'test_email'", output)
        self.assertRegex(output, r"Message from 127\.0\.0\.1: 1 recipient\(s\), \d+ bytes -> 250 OK queued as 7")
        self.assertNotIn("a@example.test", output)

    def test_invalid_template_data_is_permanent_error(self):
        transport = StubTransport()
        port = self.start(transport, templates=TemplateService(_ROOT / "email_templates"))
        raw = EmailMessage()
        raw["X-Template"] = "test_email"
        raw.set_content("{}")
        with smtplib.SMTP("127.0.0.1", port, timeout=10) as client:
            with self.assertRaises(smtplib.SMTPDataError) as ctx:
                client.send_message(raw, from_addr="me@example.test", to_addrs=["a@example.test"])
        self.assertEqual(ctx.exception.smtp_code, 554)
        self.assertEqual(transport.messages, [])

    def test_provider_rejection_is_permanent_error(self):
        port = self.start(StubTransport(MailDeliveryError("no")))
        with self.assertRaises(smtplib.SMTPDataError) as ctx:
            self.send(port)
        self.assertEqual(ctx.exception.smtp_code, 554)

    def test_provider_credential_rejection_is_temporary_error(self):
        for status in (401, 403):
            port = self.start(StubTransport(MailDeliveryError("no", status_code=status)))
            with self.assertRaises(smtplib.SMTPDataError) as ctx:
                self.send(port)
            self.assertEqual(ctx.exception.smtp_code, 451)

    def test_connection_failure_is_temporary_error(self):
        port = self.start(StubTransport(MailConnectionError("down")))
        with self.assertRaises(smtplib.SMTPDataError) as ctx:
            self.send(port)
        self.assertEqual(ctx.exception.smtp_code, 451)

    def test_authentication_is_enforced(self):
        transport = StubTransport()
        port = self.start(transport, allow_anonymous=False, auth_username="user", auth_password="secret")

        with self.assertRaises(smtplib.SMTPException):
            self.send(port)
        with self.assertRaises(smtplib.SMTPAuthenticationError):
            self.send(port, login=("user", "wrong"))
        self.assertEqual(transport.messages, [])

        self.send(port, login=("user", "secret"))
        self.assertEqual(len(transport.messages), 1)

    def test_failed_logins_are_throttled(self):
        transport = StubTransport()
        port = self.start(transport, allow_anonymous=False, auth_username="user", auth_password="secret")

        for _ in range(smtp_server.AUTH_MAX_FAILURES):
            with self.assertRaises(smtplib.SMTPAuthenticationError):
                self.send(port, login=("user", "wrong"))

        with self.assertRaises(smtplib.SMTPAuthenticationError):
            self.send(port, login=("user", "secret"))
        self.assertEqual(transport.messages, [])

    def test_busy_server_answers_temporary_error(self):
        handler = smtp_server.EcomailHandler(MailService(make_config(), transport=StubTransport()), max_concurrent=1)
        handler.in_flight = 1
        envelope = mock.Mock(content=b"", original_content=b"", rcpt_tos=["a@example.test"])

        reply = asyncio.run(handler.handle_DATA(None, None, envelope))

        self.assertTrue(reply.startswith("451"))
        self.assertEqual(handler.in_flight, 1)

    def test_oversized_message_is_rejected(self):
        transport = StubTransport()
        port = self.start(transport, max_message_size=1024)
        raw = EmailMessage()
        raw["Subject"] = "Big"
        raw.set_content("x" * 5000)
        with smtplib.SMTP("127.0.0.1", port, timeout=10) as client:
            with self.assertRaises(smtplib.SMTPException):
                client.send_message(raw, from_addr="me@example.test", to_addrs=["a@example.test"])
        self.assertEqual(transport.messages, [])


@unittest.skipIf(aiosmtpd is None, "aiosmtpd is not installed")
class HealthcheckTests(unittest.TestCase):
    def test_probe_host_maps_wildcards_to_loopback(self):
        self.assertEqual(smtp_server.probe_host(None), "127.0.0.1")
        self.assertEqual(smtp_server.probe_host("0.0.0.0"), "127.0.0.1")
        self.assertEqual(smtp_server.probe_host("::"), "::1")
        self.assertEqual(smtp_server.probe_host("10.1.2.3"), "10.1.2.3")

    def test_healthcheck_connects_to_the_bound_host(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        config = smtp_server.SmtpServerConfig(host="127.0.0.1", port=port, allow_anonymous=True)
        controller = smtp_server.build_controller(
            config, MailService(make_config(), transport=StubTransport())
        )
        controller.start()
        self.addCleanup(controller.stop)
        env = {"SMTP_HOST": "127.0.0.1", "SMTP_PORT": str(port)}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(smtp_server.healthcheck(), 0)


if __name__ == "__main__":
    unittest.main()
