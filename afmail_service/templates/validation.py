from __future__ import annotations

from pathlib import Path

from .loader import TemplateLoader


class TemplateDirectoryValidator:
    def __init__(
        self,
        template_directory: str | Path,
    ) -> None:
        self._loader = TemplateLoader(
            template_directory
        )

    def validate_all(self) -> list[str]:
        templates = self._loader.load_all()
        return sorted(templates)