import json
import logging
import os
import sys
import unittest
from unittest import mock

from afmail_service import logging_config
from afmail_service.exceptions import MailConfigurationError


class LoggingConfigTests(unittest.TestCase):
    def setUp(self):
        root = logging.getLogger()
        saved = root.handlers[:], root.level
        self.addCleanup(lambda: (root.handlers.__setitem__(slice(None), saved[0]), root.setLevel(saved[1])))

    def configure(self, **env):
        with mock.patch.dict(os.environ, env, clear=True):
            logging_config.configure_logging()
        return logging.getLogger().handlers[0]

    def test_json_format_includes_message_ref_extras_and_exception(self):
        handler = self.configure(LOG_FORMAT="json")
        token = logging_config.message_ref.set("abc123")
        try:
            try:
                raise ValueError("boom")
            except ValueError:
                record = logging.getLogger("t").makeRecord(
                    "t", logging.ERROR, __file__, 1, "sent %s", ("ok",), sys.exc_info(),
                    extra={"mail_message_id": 7},
                )
            self.assertTrue(handler.filter(record))
            entry = json.loads(handler.format(record))
        finally:
            logging_config.message_ref.reset(token)

        self.assertEqual(entry["message"], "sent ok")
        self.assertEqual(entry["message_ref"], "abc123")
        self.assertEqual(entry["mail_message_id"], 7)
        self.assertEqual(entry["level"], "ERROR")
        self.assertIn("ValueError: boom", entry["exception"])

    def test_level_is_applied(self):
        self.configure(LOG_LEVEL="warning")
        self.assertEqual(logging.getLogger().level, logging.WARNING)

    def test_invalid_settings_are_rejected(self):
        for env in ({"LOG_LEVEL": "loud"}, {"LOG_FORMAT": "xml"}):
            with self.subTest(env=env):
                with self.assertRaises(MailConfigurationError):
                    self.configure(**env)


if __name__ == "__main__":
    unittest.main()
