from __future__ import annotations

import html
import logging
from collections.abc import Iterable, Mapping
from string import Template
from typing import Any

from ..message import (
    MailAttachment,
    MailMessage,
)
from .model import EmailTemplate
from .values import TemplateVariableError, TemplateVariableProcessor

logger = logging.getLogger(__name__)


REDACTED = "[REDACTED]"


class TemplateRenderError(ValueError):
    pass


class TemplateRenderer:
    def __init__(self) -> None:
        self._processor = (
            TemplateVariableProcessor()
        )

    def render(
        self,
        template: EmailTemplate,
        *,
        to: str | Iterable[str],
        variables: Mapping[str, Any],
        cc: str | Iterable[str] | None = None,
        bcc: str | Iterable[str] | None = None,
        reply_to: str | None = None,
        recipient_names: Mapping[str, str] | None = None,
        attachments: Iterable[MailAttachment] | None = None,
    ) -> MailMessage:
        try:
            prepared = self._processor.prepare(
                template,
                supplied_variables=variables,
            )
        except TemplateVariableError as exc:
            raise TemplateVariableError(
                f"Template {template.id!r}: {exc}"
            ) from exc

        html_variables = (
            {
                name: html.escape(
                    value,
                    quote=True,
                )
                for name, value in prepared.items()
            }
            if template.body.html
            else prepared
        )

        try:
            subject = Template(
                template.subject
            ).substitute(prepared)

            text_body = Template(
                template.body.text
            ).substitute(prepared)

            html_body = Template(
                template.body.html
            ).substitute(html_variables)

            rendered_headers = {
                name: Template(value).substitute(
                    prepared
                )
                for name, value
                in template.headers.items()
            }

        except KeyError as exc:
            raise TemplateRenderError(
                f"Template {template.id!r} is missing "
                f"variable: {exc.args[0]}"
            ) from exc

        except ValueError as exc:
            raise TemplateRenderError(
                f"Invalid syntax in template {template.id!r}: {exc}"
            ) from exc

        if "\r" in subject or "\n" in subject:
            raise TemplateRenderError(
                "Rendered subject cannot contain "
                "newline characters"
            )

        logger.debug(
            "Rendered template %r (%d variable(s))",
            template.id,
            len(prepared),
        )

        return MailMessage.create(
            to=to,
            cc=cc,
            bcc=bcc,
            reply_to=reply_to,
            recipient_names=recipient_names,
            attachments=attachments,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            headers=rendered_headers,
        )

    @staticmethod
    def sanitize_variables_for_logging(
        template: EmailTemplate,
        variables: Mapping[str, Any],
    ) -> dict[str, Any]:
        result: dict[str, Any] = {}

        for name, value in variables.items():
            definition = (
                template.variables.get(name)
            )

            if (
                definition is not None
                and definition.sensitive
            ):
                result[name] = REDACTED
            else:
                result[name] = value

        return result