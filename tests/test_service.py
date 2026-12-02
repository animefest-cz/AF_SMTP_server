import asyncio
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
for _path in (_ROOT, _ROOT / "src", Path(__file__).resolve().parent):
    if _path.is_dir() and str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from afmail_service import (
    DeliveryResult,
    EcomailTemplateMessage,
    MailConnectionError,
    MailDeliveryError,
    MailRateLimitError,
    MailService,
    MailServiceClosedError,
)

from _support import TEST_RECIPIENT, make_config, make_message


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
        transport = StubTransport(
            [MailRateLimitError("rate limited", retry_after=9), DeliveryResult(42, 1, 0)]
        )
        sleeps = []
        service = MailService(self.config, transport=transport, sleeper=sleeps.append)

        self.assertTrue(service.send(self.message))
        self.assertEqual(sleeps, [9])
        self.assertEqual(len(transport.calls), 2)

    def test_delivery_error_is_not_retried_and_send_returns_false(self):
        transport = StubTransport([MailDeliveryError("rejected")])
        service = MailService(self.config, transport=transport, sleeper=lambda _: None)

        self.assertFalse(service.send(self.message))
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
            self.assertFalse(service.send(self.message))
        self.assertIn("rejected", logs.output[0])

        with self.assertLogs("afmail_service.service", level="INFO") as logs:
            self.assertTrue(service.send(self.message))
        self.assertIn("accepted", logs.output[0])

    def test_raise_on_failure_propagates_delivery_error(self):
        transport = StubTransport([MailDeliveryError("rejected")])
        service = MailService(self.config, transport=transport, sleeper=lambda _: None)

        with self.assertRaisesRegex(MailDeliveryError, "rejected"):
            service.send(self.message, raise_on_failure=True)

        self.assertEqual(len(transport.calls), 1)

    def test_provider_template_uses_template_transport(self):
        message = EcomailTemplateMessage.create(
            template_id=17,
            to=TEST_RECIPIENT,
            subject="Template subject",
            variables={"first_name": "Test"},
        )
        transport = StubTransport([DeliveryResult(43, 1, 0)])
        service = MailService(self.config, transport=transport)

        self.assertTrue(service.send_provider_template(message))
        self.assertEqual(transport.calls, [("send_template", message)])

    def test_async_send_uses_transport_and_returns_success(self):
        transport = StubTransport([DeliveryResult(44, 1, 0)])
        service = MailService(self.config, transport=transport)

        self.assertTrue(asyncio.run(service.send_async(self.message)))
        self.assertEqual(transport.calls, [("send", self.message)])

    def test_async_detailed_send_returns_transport_result(self):
        result = DeliveryResult(45, 1, 0)
        transport = StubTransport([result])
        service = MailService(self.config, transport=transport)

        self.assertIs(asyncio.run(service.send_detailed_async(self.message)), result)

    def test_closed_service_rejects_send_before_transport_call(self):
        transport = StubTransport([])
        service = MailService(self.config, transport=transport)
        service.close()

        with self.assertRaises(MailServiceClosedError):
            service.send_detailed(self.message)

        self.assertEqual(transport.calls, [])


if __name__ == "__main__":
    unittest.main()
