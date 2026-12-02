from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from ..message import (
    MailAttachment,
    MailMessage,
)
from .loader import TemplateLoader
from .renderer import TemplateRenderer


class TemplateService:
    def __init__(
        self,
        template_directory: str | Path,
    ) -> None:
        self._loader = TemplateLoader(
            template_directory
        )

        self._renderer = TemplateRenderer()

    def create_message(
        self,
        template_name: str,
        *,
        to: str | Iterable[str],
        variables: Mapping[str, Any],
        cc: str | Iterable[str] | None = None,
        bcc: str | Iterable[str] | None = None,
        reply_to: str | None = None,
        recipient_names: Mapping[str, str] | None = None,
        attachments: Iterable[MailAttachment] | None = None,
    ) -> MailMessage:
        template = self._loader.load(
            template_name
        )

        return self._renderer.render(
            template,
            to=to,
            variables=variables,
            cc=cc,
            bcc=bcc,
            reply_to=reply_to,
            recipient_names=recipient_names,
            attachments=attachments,
        )