from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from string import Template
from typing import Any

from .model import (
    EmailTemplate,
    TemplateBody,
    TemplateVariableDefinition,
    TemplateVariableType,
)

logger = logging.getLogger(__name__)

MAX_TEMPLATE_SIZE = 1_000_000
MAX_VARIABLES = 100
MAX_VARIABLE_LENGTH = 100_000
SUPPORTED_TEMPLATE_VERSION = 1

VARIABLE_NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
TEMPLATE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


class TemplateError(ValueError):
    """Base exception for template loading and validation errors."""


class TemplateValidationError(TemplateError):
    """Raised when a template is missing or has invalid content."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise TemplateValidationError(message)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_fields(
    raw: dict[str, Any], allowed: set[str], required: set[str], label: str
) -> None:
    unknown = set(raw) - allowed
    _require(not unknown, f"{label} contains unknown fields: {', '.join(sorted(unknown))}")
    missing = required - set(raw)
    _require(not missing, f"{label} is missing fields: {', '.join(sorted(missing))}")


class TemplateLoader:
    def __init__(self, template_directory: str | Path) -> None:
        self._directory = Path(template_directory).resolve()
        self._cache: dict[Path, tuple[int, int, EmailTemplate]] = {}

    def load(self, template_name: str) -> EmailTemplate:
        path = self._resolve_path(template_name)

        try:
            stat = path.stat()
        except FileNotFoundError as exc:
            raise TemplateValidationError(
                f"Template not found: {template_name!r}"
            ) from exc

        signature = (stat.st_mtime_ns, stat.st_size)
        cached = self._cache.get(path)
        if cached is not None and cached[:2] == signature:
            return cached[2]

        _require(
            stat.st_size <= MAX_TEMPLATE_SIZE,
            f"Template {template_name!r} exceeds the maximum size of "
            f"{MAX_TEMPLATE_SIZE} bytes",
        )

        try:
            with path.open(encoding="utf-8") as file:
                raw = json.load(file)
        except json.JSONDecodeError as exc:
            raise TemplateValidationError(
                f"Invalid JSON in template {template_name!r} at line "
                f"{exc.lineno}, column {exc.colno}: {exc.msg}"
            ) from exc

        template = _parse_template(raw, template_name)
        self._cache[path] = (*signature, template)
        logger.debug("Loaded template %r from %s", template_name, path)
        return template

    def load_all(self) -> dict[str, EmailTemplate]:
        _require(
            self._directory.is_dir(),
            "Template directory does not exist or is not a directory: "
            f"{self._directory}",
        )

        templates: dict[str, EmailTemplate] = {}
        for path in sorted(self._directory.glob("*.json")):
            template = self.load(path.name)
            _require(
                template.id not in templates,
                f"Duplicate template id: {template.id!r}",
            )
            templates[template.id] = template
        return templates

    def _resolve_path(self, template_name: str) -> Path:
        _require(isinstance(template_name, str), "Template name must be a string")
        template_name = template_name.strip()
        _require(bool(template_name), "Template name cannot be empty")

        name_path = Path(template_name)
        _require(
            not name_path.is_absolute(), "Absolute template paths are not allowed"
        )

        filename = template_name if name_path.suffix else f"{template_name}.json"
        candidate = (self._directory / filename).resolve()

        _require(
            candidate.is_relative_to(self._directory),
            "Template path escapes the configured template directory",
        )
        _require(
            candidate.suffix.lower() == ".json",
            "Templates must use the .json extension",
        )
        return candidate


def _parse_template(raw: Any, template_name: str) -> EmailTemplate:
    _require(
        isinstance(raw, dict),
        f"Template {template_name!r} must contain a JSON object",
    )
    _check_fields(
        raw,
        {"version", "id", "description", "variables", "subject", "body"},
        {"version", "id", "variables", "subject", "body"},
        f"Template {template_name!r}",
    )

    version = raw["version"]
    _require(_is_int(version), "Template version must be an integer")
    _require(
        version == SUPPORTED_TEMPLATE_VERSION,
        f"Unsupported template version: {version!r}. "
        f"Supported version: {SUPPORTED_TEMPLATE_VERSION}",
    )

    template_id = raw["id"]
    _require(
        isinstance(template_id, str) and bool(template_id.strip()),
        "Template id must be a non-empty string",
    )
    template_id = template_id.strip()
    _require(
        TEMPLATE_ID_PATTERN.fullmatch(template_id) is not None,
        "Template id may contain only letters, numbers, dots, "
        "underscores and hyphens",
    )

    subject = raw["subject"]
    _require(
        isinstance(subject, str) and bool(subject.strip()),
        "Template subject must be a non-empty string",
    )
    _require(
        "\r" not in subject and "\n" not in subject,
        "Template subject cannot contain newline characters",
    )

    _require(
        isinstance(raw.get("description", ""), str), "description must be a string"
    )

    template = EmailTemplate(
        id=template_id,
        variables=_parse_variables(raw["variables"]),
        subject=subject,
        body=_parse_body(raw["body"]),
    )
    _validate_placeholders(template)
    return template


def _parse_body(raw: Any) -> TemplateBody:
    _require(isinstance(raw, dict), "Template body must be a JSON object")
    _check_fields(raw, {"text", "html"}, set(), "Template body")

    text = raw.get("text", "")
    html = raw.get("html", "")
    _require(isinstance(text, str), "body.text must be a string")
    _require(isinstance(html, str), "body.html must be a string")
    _require(bool(text or html), "Template must contain a text or HTML body")
    return TemplateBody(text=text, html=html)


def _parse_variables(raw: Any) -> dict[str, TemplateVariableDefinition]:
    _require(isinstance(raw, dict), "variables must be a JSON object")
    _require(
        len(raw) <= MAX_VARIABLES,
        f"A template can declare at most {MAX_VARIABLES} variables",
    )
    return {name: _parse_variable(name, item) for name, item in raw.items()}


def _parse_variable(name: str, raw: Any) -> TemplateVariableDefinition:
    _require(
        isinstance(name, str) and VARIABLE_NAME_PATTERN.fullmatch(name) is not None,
        f"Invalid variable name: {name!r}",
    )
    _require(isinstance(raw, dict), f"Definition for variable {name!r} must be an object")
    _check_fields(
        raw,
        {"type", "required", "allow_empty", "default", "format", "max_length"},
        set(),
        f"Variable {name!r}",
    )

    raw_type = raw.get("type", "string")
    try:
        variable_type = TemplateVariableType(raw_type)
    except ValueError as exc:
        supported = ", ".join(item.value for item in TemplateVariableType)
        raise TemplateValidationError(
            f"Variable {name!r} has unsupported type {raw_type!r}. "
            f"Supported types: {supported}"
        ) from exc

    required = raw.get("required", True)
    allow_empty = raw.get("allow_empty", False)
    _require(isinstance(required, bool), f"{name}.required must be a boolean")
    _require(isinstance(allow_empty, bool), f"{name}.allow_empty must be a boolean")

    value_format = raw.get("format")
    _require(
        value_format is None or isinstance(value_format, str),
        f"{name}.format must be a string",
    )

    max_length = raw.get("max_length")
    if max_length is not None:
        _require(_is_int(max_length), f"{name}.max_length must be an integer")
        _require(
            1 <= max_length <= MAX_VARIABLE_LENGTH,
            f"{name}.max_length must be between 1 and {MAX_VARIABLE_LENGTH}",
        )

    has_default = "default" in raw
    _require(
        not (required and has_default),
        f"Variable {name!r} cannot be required and also define a default",
    )
    _require(
        required or has_default or allow_empty,
        f"Optional variable {name!r} must either define a default "
        "or set allow_empty to true",
    )

    default = raw.get("default")
    if has_default:
        _validate_default(name, variable_type, default, allow_empty, max_length)

    return TemplateVariableDefinition(
        type=variable_type,
        required=required,
        allow_empty=allow_empty,
        default=default,
        format=value_format,
        max_length=max_length,
    )


def _validate_default(
    name: str,
    variable_type: TemplateVariableType,
    default: Any,
    allow_empty: bool,
    max_length: int | None,
) -> None:
    if default is None:
        return

    kind = TemplateVariableType
    label = f"Default for variable {name!r}"

    if variable_type in {kind.STRING, kind.DATE, kind.DATETIME}:
        _require(isinstance(default, str), f"{label} must be a string")

    if variable_type == kind.STRING:
        _require(allow_empty or bool(default), f"{label} cannot be empty")
        _require(
            max_length is None or len(default) <= max_length,
            f"{label} exceeds maximum length of {max_length}",
        )
    elif variable_type == kind.INTEGER:
        _require(_is_int(default), f"{label} must be an integer")
    elif variable_type == kind.NUMBER:
        _require(
            _is_int(default) or isinstance(default, float),
            f"{label} must be a number",
        )
    elif variable_type == kind.BOOLEAN:
        _require(isinstance(default, bool), f"{label} must be a boolean")


def _extract_placeholders(text: str) -> set[str]:
    placeholders: set[str] = set()
    for match in Template.pattern.finditer(text):
        _require(
            match.group("invalid") is None,
            f"Invalid template placeholder syntax near position {match.start()}",
        )
        name = match.group("named") or match.group("braced")
        if name:
            placeholders.add(name)
    return placeholders


def _validate_placeholders(template: EmailTemplate) -> None:
    used = (
        _extract_placeholders(template.subject)
        | _extract_placeholders(template.body.text)
        | _extract_placeholders(template.body.html)
    )
    declared = set(template.variables)

    undeclared = used - declared
    _require(
        not undeclared,
        f"Template uses undeclared variables: {', '.join(sorted(undeclared))}",
    )
    unused = declared - used
    _require(
        not unused,
        f"Template declares unused variables: {', '.join(sorted(unused))}",
    )
