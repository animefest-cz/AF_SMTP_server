import asyncio
import unittest

from _support import TEST_RECIPIENT, make_config, make_message

from afmail_service.exceptions import (
    MailConnectionError,
    MailDeliveryError,
    MailRateLimitError,
    MailTimeoutError,
)
from afmail_service.provider_template import EcomailTemplateMessage
from afmail_service.service import MailService
from afmail_service.transport import DeliveryResult


class StubTransport:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def _next(self, operation, message):
        self.calls.append((operation, message))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def send(self, message):
        return self._next("send", message)

    def send_template(self, message):
        return self._next("send_template", message)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.config = make_config(retry_attempts=3, retry_delay_seconds=2)
        self.message = make_message()

    def test_send_detailed_returns_transport_result(self):
        result = DeliveryResult(42, 1, 0)
        transport = StubTransport([result])
        service = MailService(self.config, transport=transport)

        self.assertIs(service.send_detailed(self.message), result)
        self.assertEqual(transport.calls, [("send", self.message)])

    def test_retries_connection_errors_with_exponential_delay(self):
        result = DeliveryResult(42, 1, 0)
        transport = StubTransport([MailConnectionError("offline"), result])
        sleeps = []
        service = MailService(
            self.config,
            transport=transport,
            sleeper=sleeps.append,
            jitter=lambda minimum, maximum: 0,
        )

        self.assertIs(service.send_detailed(self.message), result)
        self.assertEqual(len(transport.calls), 2)
        self.assertEqual(sleeps, [2])

    def test_rate_limit_uses_retry_after(self):
        result = DeliveryResult(42, 1, 0)
        transport = StubTransport([MailRateLimitError("rate limited", retry_after=9), result])
        sleeps = []
        service = MailService(self.config, transport=transport, sleeper=sleeps.append)

        self.assertIs(service.send_detailed(self.message), result)
        self.assertEqual(sleeps, [9])
        self.assertEqual(len(transport.calls), 2)

    def test_timeout_is_not_retried_because_the_message_may_be_sent(self):
        transport = StubTransport([MailTimeoutError("slow"), DeliveryResult(42, 1, 0)])
        sleeps = []
        service = MailService(self.config, transport=transport, sleeper=sleeps.append)

        with self.assertRaises(MailConnectionError) as context:
            service.send_detailed(self.message)

        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(sleeps, [])
        self.assertEqual(context.exception.attempts, 1)

    def test_delivery_error_is_not_retried(self):
        transport = StubTransport([MailDeliveryError("rejected")])
        service = MailService(self.config, transport=transport, sleeper=lambda _: None)

        with self.assertRaises(MailDeliveryError):
            service.send_detailed(self.message)
        self.assertEqual(transport.calls, [("send", self.message)])

    def test_exhausted_retries_report_attempt_count_and_original_cause(self):
        failures = [
            MailConnectionError("offline", status_code=503)
            for _ in range(self.config.retry_attempts)
        ]
        transport = StubTransport(failures)
        sleeps = []
        service = MailService(
            self.config,
            transport=transport,
            sleeper=sleeps.append,
            jitter=lambda minimum, maximum: 0,
        )

        with self.assertRaises(MailConnectionError) as context:
            service.send_detailed(self.message)

        self.assertEqual(len(transport.calls), self.config.retry_attempts)
        self.assertEqual(sleeps, [2, 4])
        self.assertEqual(context.exception.attempts, self.config.retry_attempts)
        self.assertEqual(context.exception.status_code, 503)
        self.assertIs(context.exception.__cause__, failures[-1])

    def test_send_logs_rejections_and_accepted_delivery(self):
        service = MailService(
            self.config,
            transport=StubTransport(
                [MailDeliveryError("rejected"), DeliveryResult(46, 1, 0)]
            ),
        )

        with self.assertLogs("afmail_service.service", level="ERROR") as logs:
            with self.assertRaises(MailDeliveryError):
                service.send_detailed(self.message)
        self.assertIn("rejected", logs.output[0])

        with self.assertLogs("afmail_service.service", level="INFO") as logs:
            service.send_detailed(self.message)
        self.assertIn("accepted", logs.output[0])

    def test_provider_template_uses_template_transport(self):
        message = EcomailTemplateMessage.create(
            template_id=17,
            to=TEST_RECIPIENT,
            subject="Template subject",
            variables={"first_name": "Test"},
        )
        transport = StubTransport([DeliveryResult(43, 1, 0)])
        service = MailService(self.config, transport=transport)

        service.send_provider_template_detailed(message)
        self.assertEqual(transport.calls, [("send_template", message)])

    def test_async_detailed_send_returns_transport_result(self):
        result = DeliveryResult(45, 1, 0)
        transport = StubTransport([result])
        service = MailService(self.config, transport=transport)

        self.assertIs(asyncio.run(service.send_detailed_async(self.message)), result)


if __name__ == "__main__":
    unittest.main()
