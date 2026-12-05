import io
import json
import unittest
import urllib.error

from _support import (
    TEST_RECIPIENT,
    TEST_REPLY_TO,
    make_config,
    make_message,
)

from afmail_service.exceptions import (
    MailConnectionError,
    MailDeliveryError,
    MailRateLimitError,
    MailTimeoutError,
)
from afmail_service.message import MailAttachment
from afmail_service.provider_template import EcomailTemplateMessage
from afmail_service.transport import EcomailTransport


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self):
        return self.payload


class RecordingOpener:
    def __init__(self, payload=None, error=None):
        self.payload = (
            {"results": {"total_accepted_recipients": 1, "total_rejected_recipients": 0, "id": 42}}
            if payload is None
            else payload
        )
        self.error = error
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append((request, timeout))
        if self.error is not None:
            raise self.error
        return FakeResponse(self.payload)


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.config = make_config(
            timeout_seconds=4.5,
            click_tracking=True,
            open_tracking=False,
            api_url="https://mail.example.test/message",
            template_api_url="https://mail.example.test/template",
        )

    def transport_with_http_error(self, status, body, headers=None):
        error = urllib.error.HTTPError(
            self.config.api_url,
            status,
            "provider error",
            headers or {},
            io.BytesIO(body),
        )
        return EcomailTransport(
            self.config,
            opener=RecordingOpener(error=error),
        )

    def test_message_request_encodes_payload_and_parses_result(self):
        opener = RecordingOpener()
        transport = EcomailTransport(self.config, opener=opener)
        attachment = MailAttachment.from_bytes(
            name="note.txt",
            mime_type="text/plain",
            content=b"test attachment",
        )
        message = make_message(
            reply_to=TEST_REPLY_TO,
            attachments=[attachment],
        )

        result = transport.send(message)

        request, timeout = opener.requests[0]
        payload = json.loads(request.data.decode("utf-8"))
        body = payload["message"]
        self.assertEqual(request.full_url, self.config.api_url)
        self.assertEqual(request.get_header("Key"), self.config.api_key)
        self.assertEqual(request.get_header("Content-type"), "application/json; charset=utf-8")
        self.assertEqual(timeout, self.config.timeout_seconds)
        self.assertEqual(body["to"], [{"email": TEST_RECIPIENT}])
        self.assertEqual(body["subject"], message.subject)
        self.assertEqual(body["from_email"], self.config.sender)
        self.assertEqual(body["from_name"], self.config.sender_name)
        self.assertEqual(body["reply_to"], TEST_REPLY_TO)
        self.assertEqual(body["text"], message.text_body)
        self.assertEqual(body["html"], message.html_body)
        self.assertEqual(body["options"], {"click_tracking": True, "open_tracking": False})
        self.assertEqual(
            body["attachments"],
            [{"type": "text/plain", "name": "note.txt", "content": attachment.content_base64}],
        )
        self.assertEqual(result.message_id, 42)
        self.assertEqual(result.accepted_recipients, 1)
        self.assertEqual(result.rejected_recipients, 0)

    def test_template_request_encodes_template_and_merge_variables(self):
        opener = RecordingOpener()
        transport = EcomailTransport(self.config, opener=opener)
        message = EcomailTemplateMessage.create(
            template_id=321,
            to=TEST_RECIPIENT,
            subject="Template subject",
            variables={"first_name": "Test", "order_number": 8},
        )

        result = transport.send_template(message)

        request, timeout = opener.requests[0]
        body = json.loads(request.data.decode("utf-8"))["message"]
        self.assertEqual(request.full_url, self.config.template_api_url)
        self.assertEqual(timeout, self.config.timeout_seconds)
        self.assertEqual(body["template_id"], 321)
        self.assertEqual(body["subject"], "Template subject")
        self.assertEqual(body["to"], [{"email": TEST_RECIPIENT}])
        self.assertEqual(
            body["global_merge_vars"],
            [
                {"name": "first_name", "content": "Test"},
                {"name": "order_number", "content": 8},
            ],
        )
        self.assertEqual(result.message_id, 42)

    def test_message_sender_fields_override_defaults(self):
        transport = EcomailTransport(self.config)
        for message in (
            make_message(sender="app@example.test", sender_name="App", reply_to="help@example.test"),
            EcomailTemplateMessage.create(
                template_id=1, to=TEST_RECIPIENT, subject="Hi",
                sender="app@example.test", sender_name="App", reply_to="help@example.test",
            ),
        ):
            with self.subTest(message=message):
                if isinstance(message, EcomailTemplateMessage):
                    body = transport._build_template_payload(message)["message"]
                else:
                    body = transport._build_message_payload(message)["message"]
                self.assertEqual((body["from_email"], body["from_name"], body["reply_to"]),
                                 ("app@example.test", "App", "help@example.test"))

    def test_template_sender_validation(self):
        for overrides in ({"sender": "invalid"}, {"sender_name": "bad\nname"}):
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValueError):
                    EcomailTemplateMessage.create(
                        template_id=1, to=TEST_RECIPIENT, subject="Hi", **overrides,
                    )

    def test_zero_accepted_recipients_is_a_delivery_error(self):
        opener = RecordingOpener(
            {"results": {"total_accepted_recipients": 0, "total_rejected_recipients": 1}}
        )

        with self.assertRaisesRegex(MailDeliveryError, "did not accept any recipients"):
            EcomailTransport(self.config, opener=opener).send(make_message())

    def test_malformed_responses_are_delivery_errors(self):
        payloads = (b"not-json", {}, {"results": []})
        for payload in payloads:
            with self.subTest(payload=payload):
                transport = EcomailTransport(
                    self.config,
                    opener=RecordingOpener(payload=payload),
                )
                with self.assertRaises(MailDeliveryError):
                    transport.send(make_message())

    def test_http_statuses_are_classified_by_retryability(self):
        cases = (
            (401, MailDeliveryError),
            (403, MailDeliveryError),
            (422, MailDeliveryError),
            (500, MailConnectionError),
        )
        for status, expected_error in cases:
            with self.subTest(status=status):
                transport = self.transport_with_http_error(
                    status,
                    b'{"error":"failure"}',
                )
                with self.assertRaises(expected_error) as context:
                    transport.send(make_message())
                self.assertEqual(context.exception.status_code, status)
                self.assertEqual(context.exception.retryable, expected_error is MailConnectionError)

    def test_delivery_error_includes_provider_detail(self):
        transport = self.transport_with_http_error(422, b'{"message":"Invalid sender"}')

        with self.assertRaises(MailDeliveryError) as context:
            transport.send(make_message())

        self.assertEqual(context.exception.status_code, 422)
        self.assertEqual(context.exception.detail, "Invalid sender")
        self.assertFalse(context.exception.retryable)

    def test_rate_limit_includes_retry_after(self):
        transport = self.transport_with_http_error(
            429,
            b'{"error":"rate"}',
            {"Retry-After": "7"},
        )

        with self.assertRaises(MailRateLimitError) as context:
            transport.send(make_message())

        self.assertEqual(context.exception.retry_after, 7.0)
        self.assertTrue(context.exception.retryable)

    def test_network_errors_are_connection_errors(self):
        error = urllib.error.URLError("connection refused")
        transport = EcomailTransport(self.config, opener=RecordingOpener(error=error))

        with self.assertRaises(MailConnectionError) as context:
            transport.send(make_message())

        self.assertTrue(context.exception.retryable)

    def test_timeouts_are_not_retryable(self):
        for error in (TimeoutError("timed out"), urllib.error.URLError(TimeoutError("timed out"))):
            with self.subTest(error=error):
                transport = EcomailTransport(self.config, opener=RecordingOpener(error=error))
                with self.assertRaises(MailTimeoutError) as context:
                    transport.send(make_message())
                self.assertFalse(context.exception.retryable)


if __name__ == "__main__":
    unittest.main()
