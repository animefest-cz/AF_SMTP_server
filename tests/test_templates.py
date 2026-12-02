import json
import sys
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
for _path in (_PROJECT_ROOT, _PROJECT_ROOT / "src"):
    if _path.is_dir() and str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from afmail_service.templates import (
    TemplateDirectoryValidator,
    TemplateLoader,
    TemplateService,
    TemplateValidationError,
    TemplateVariableError,
)

from _support import TEST_RECIPIENT


class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.template_dir = Path(__file__).resolve().parents[1] / "email_templates"
        self.service = TemplateService(self.template_dir)
        self.variables = {
            "name": "Example",
            "test_id": 123,
            "test_date": date(2026, 11, 20),
        }

    @staticmethod
    def write_template(directory, template):
        path = Path(directory) / f"{template['id']}.json"
        path.write_text(json.dumps(template), encoding="utf-8")
        return path

    def test_validate_and_render_repository_template(self):
        self.assertEqual(
            TemplateDirectoryValidator(self.template_dir).validate_all(),
            ["test_email"],
        )
        message = self.service.create_message(
            "test_email",
            to=TEST_RECIPIENT,
            variables=self.variables,
        )

        self.assertEqual(message.to, (TEST_RECIPIENT,))
        self.assertEqual(message.subject, "Test email 123")
        self.assertEqual(
            message.text_body,
            "Hello Example. Test 123 was created on 20.11.2026.",
        )
        self.assertIn("<h1>Hello Example</h1>", message.html_body)

    def test_html_variables_are_escaped_without_changing_text(self):
        message = self.service.create_message(
            "test_email",
            to=TEST_RECIPIENT,
            variables={
                **self.variables,
                "name": "<script>test</script>",
            },
        )

        self.assertIn("&lt;script&gt;test&lt;/script&gt;", message.html_body)
        self.assertIn("<script>test</script>", message.text_body)

    def test_loader_reuses_cached_template_until_file_changes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "welcome.json"
            template = {
                "version": 1,
                "id": "welcome",
                "variables": {},
                "subject": "Original",
                "body": {"text": "Body", "html": ""},
            }
            path = self.write_template(directory, template)
            loader = TemplateLoader(directory)

            first = loader.load("welcome")
            self.assertIs(loader.load("welcome"), first)

            template["subject"] = "Updated subject"
            path.write_text(json.dumps(template), encoding="utf-8")
            self.assertEqual(loader.load("welcome").subject, "Updated subject")

    def test_missing_and_invalid_variables_are_rejected(self):
        invalid_cases = (
            (
                "missing required variable",
                {"name": "Example", "test_id": 123},
            ),
            (
                "wrong integer type",
                {**self.variables, "test_id": "123"},
            ),
            (
                "invalid date type",
                {**self.variables, "test_date": "not-a-date"},
            ),
            (
                "value exceeds maximum length",
                {**self.variables, "name": "x" * 101},
            ),
            (
                "undeclared variable",
                {**self.variables, "unexpected": "value"},
            ),
        )
        for description, variables in invalid_cases:
            with self.subTest(case=description):
                with self.assertRaises(TemplateVariableError):
                    self.service.create_message(
                        "test_email",
                        to=TEST_RECIPIENT,
                        variables=variables,
                    )

    def test_optional_variable_default_is_rendered(self):
        with TemporaryDirectory() as directory:
            template = {
                "version": 1,
                "id": "welcome",
                "variables": {
                    "name": {
                        "type": "string",
                        "required": False,
                        "default": "friend",
                    }
                },
                "subject": "Hello ${name}",
                "body": {"text": "Hello ${name}", "html": ""},
            }
            self.write_template(directory, template)

            message = TemplateService(directory).create_message(
                "welcome",
                to=TEST_RECIPIENT,
                variables={},
            )

        self.assertEqual(message.subject, "Hello friend")
        self.assertEqual(message.text_body, "Hello friend")

    def test_undeclared_placeholder_fails_directory_validation(self):
        with TemporaryDirectory() as directory:
            template = {
                "version": 1,
                "id": "invalid",
                "variables": {},
                "subject": "${missing}",
                "body": {"text": "Body", "html": ""},
            }
            self.write_template(directory, template)

            with self.assertRaises(TemplateValidationError):
                TemplateDirectoryValidator(directory).validate_all()


if __name__ == "__main__":
    unittest.main()
