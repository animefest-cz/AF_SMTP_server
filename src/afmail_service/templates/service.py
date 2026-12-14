from __future__ import annotations

import html
import logging
from collections.abc import Iterable, Mapping
from pathlib import Path
from string import Template
from typing import Any

from ..message import MailAttachment, MailMessage
from .loader import TemplateLoader
from .values import TemplateVariableError, prepare_variables

logger = logging.getLogger(__name__)


class TemplateService:
    def __init__(self, template_directory: str | Path) -> None:
        self._loader = TemplateLoader(template_directory)

    def create_message(
        self,
        template_name: str,
        *,
        to: str | Iterable[str],
        variables: Mapping[str, Any],
        reply_to: str | None = None,
        attachments: Iterable[MailAttachment] | None = None,
        sender: str | None = None,
        sender_name: str | None = None,
    ) -> MailMessage:
        template = self._loader.load(template_name)
        logger.info("Rendering local template %r", template.id)
        try:
            values = prepare_variables(template, variables)
        except TemplateVariableError as exc:
            raise TemplateVariableError(f"Template {template.id!r}: {exc}") from exc

        # Placeholders were validated at load time, so substitution cannot fail.
        html_values = (
            {name: html.escape(value, quote=True) for name, value in values.items()}
            if template.body.html
            else values
        )

        return MailMessage.create(
            to=to,
            reply_to=reply_to,
            attachments=attachments,
            sender=sender,
            sender_name=sender_name,
            subject=Template(template.subject).substitute(values),
            text_body=Template(template.body.text).substitute(values),
            html_body=Template(template.body.html).substitute(html_values),
        )
