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

VARIABLE_NAME_PATTERN = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*$"
)

TEMPLATE_ID_PATTERN = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9_.-]*$"
)

LOCALE_PATTERN = re.compile(
    r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$"
)


class TemplateError(ValueError):
    """Base exception for template loading and validation errors."""


class TemplateNotFoundError(TemplateError):
    """Raised when a requested template does not exist."""


class TemplateValidationError(TemplateError):
    """Raised when a template has invalid content or structure."""


class TemplateLoader:
    def __init__(
        self,
        template_directory: str | Path,
    ) -> None:
        self._template_directory = Path(
            template_directory
        ).resolve()
        self._cache: dict[
            Path,
            tuple[int, int, EmailTemplate],
        ] = {}

    @property
    def template_directory(self) -> Path:
        return self._template_directory

    def load(
        self,
        template_name: str,
    ) -> EmailTemplate:
        path = self._resolve_template_path(
            template_name
        )

        try:
            file_stat = path.stat()
        except FileNotFoundError as exc:
            raise TemplateNotFoundError(
                f"Template not found: {template_name!r}"
            ) from exc

        file_size = file_stat.st_size
        signature = (file_stat.st_mtime_ns, file_size)
        cached = self._cache.get(path)

        if (
            cached is not None
            and cached[:2] == signature
        ):
            logger.debug("Template %r served from cache", template_name)
            return cached[2]

        if file_size > MAX_TEMPLATE_SIZE:
            raise TemplateValidationError(
                f"Template {template_name!r} exceeds "
                f"the maximum size of "
                f"{MAX_TEMPLATE_SIZE} bytes"
            )

        try:
            with path.open(
                mode="r",
                encoding="utf-8",
            ) as file:
                raw = json.load(file)

        except json.JSONDecodeError as exc:
            raise TemplateValidationError(
                f"Invalid JSON in template "
                f"{template_name!r} at line "
                f"{exc.lineno}, column {exc.colno}: "
                f"{exc.msg}"
            ) from exc

        template = _parse_template(
            raw=raw,
            template_name=template_name,
        )

        self._cache[path] = (*signature, template)

        logger.debug(
            "Loaded template %r (id=%r, %d variable(s)) from %s",
            template_name,
            template.id,
            len(template.variables),
            path,
        )

        return template

    def load_all(self) -> dict[str, EmailTemplate]:
        templates: dict[str, EmailTemplate] = {}

        if not self._template_directory.is_dir():
            raise TemplateValidationError(
                "Template directory does not exist or is not a directory: "
                f"{self._template_directory}"
            )

        for path in sorted(
            self._template_directory.glob("*.json")
        ):
            template = self.load(path.name)

            if template.id in templates:
                raise TemplateValidationError(
                    f"Duplicate template id: "
                    f"{template.id!r}"
                )

            templates[template.id] = template

        return templates

    def _resolve_template_path(
        self,
        template_name: str,
    ) -> Path:
        if not isinstance(template_name, str):
            raise TemplateValidationError(
                "Template name must be a string"
            )

        template_name = template_name.strip()

        if not template_name:
            raise TemplateValidationError(
                "Template name cannot be empty"
            )

        name_path = Path(template_name)

        if name_path.is_absolute():
            raise TemplateValidationError(
                "Absolute template paths are not allowed"
            )

        if name_path.suffix:
            filename = template_name
        else:
            filename = f"{template_name}.json"

        candidate = (
            self._template_directory / filename
        ).resolve()

        try:
            candidate.relative_to(
                self._template_directory
            )
        except ValueError as exc:
            raise TemplateValidationError(
                "Template path escapes the configured "
                "template directory"
            ) from exc

        if candidate.suffix.lower() != ".json":
            raise TemplateValidationError(
                "Templates must use the .json extension"
            )

        return candidate


def _parse_template(
    raw: Any,
    template_name: str,
) -> EmailTemplate:
    if not isinstance(raw, dict):
        raise TemplateValidationError(
            f"Template {template_name!r} must "
            "contain a JSON object"
        )

    allowed_top_level_fields = {
        "version",
        "id",
        "description",
        "locale",
        "variables",
        "subject",
        "body",
        "headers",
        "metadata",
    }

    required_top_level_fields = {
        "version",
        "id",
        "variables",
        "subject",
        "body",
    }

    unknown_fields = (
        set(raw) - allowed_top_level_fields
    )

    if unknown_fields:
        names = ", ".join(
            sorted(unknown_fields)
        )

        raise TemplateValidationError(
            f"Template {template_name!r} contains "
            f"unknown fields: {names}"
        )

    missing_fields = (
        required_top_level_fields - set(raw)
    )

    if missing_fields:
        names = ", ".join(
            sorted(missing_fields)
        )

        raise TemplateValidationError(
            f"Template {template_name!r} is "
            f"missing fields: {names}"
        )

    version = raw["version"]

    if (
        isinstance(version, bool)
        or not isinstance(version, int)
    ):
        raise TemplateValidationError(
            "Template version must be an integer"
        )

    if version != SUPPORTED_TEMPLATE_VERSION:
        raise TemplateValidationError(
            f"Unsupported template version: "
            f"{version!r}. Supported version: "
            f"{SUPPORTED_TEMPLATE_VERSION}"
        )

    template_id = raw["id"]

    if (
        not isinstance(template_id, str)
        or not template_id.strip()
    ):
        raise TemplateValidationError(
            "Template id must be a non-empty string"
        )

    template_id = template_id.strip()

    if not TEMPLATE_ID_PATTERN.fullmatch(
        template_id
    ):
        raise TemplateValidationError(
            "Template id may contain only letters, "
            "numbers, dots, underscores and hyphens"
        )

    subject = raw["subject"]

    if (
        not isinstance(subject, str)
        or not subject.strip()
    ):
        raise TemplateValidationError(
            "Template subject must be a "
            "non-empty string"
        )

    _validate_no_newlines(
        value=subject,
        field_name="Template subject",
    )

    body = _parse_body(raw["body"])

    description = raw.get(
        "description",
        "",
    )

    if not isinstance(description, str):
        raise TemplateValidationError(
            "description must be a string"
        )

    locale = raw.get(
        "locale",
        "en",
    )

    if (
        not isinstance(locale, str)
        or not locale.strip()
    ):
        raise TemplateValidationError(
            "locale must be a non-empty string"
        )

    locale = locale.strip()

    if not LOCALE_PATTERN.fullmatch(locale):
        raise TemplateValidationError(
            f"Invalid locale: {locale!r}"
        )

    headers = _parse_headers(
        raw.get("headers", {})
    )

    metadata = raw.get(
        "metadata",
        {},
    )

    if not isinstance(metadata, dict):
        raise TemplateValidationError(
            "metadata must be a JSON object"
        )

    variables = _parse_variables(
        raw["variables"]
    )

    template = EmailTemplate(
        version=version,
        id=template_id,
        description=description,
        locale=locale,
        variables=variables,
        subject=subject,
        body=body,
        headers=headers,
        metadata=dict(metadata),
    )

    _validate_template_placeholders(
        template
    )

    return template


def _parse_body(
    raw_body: Any,
) -> TemplateBody:
    if not isinstance(raw_body, dict):
        raise TemplateValidationError(
            "Template body must be a JSON object"
        )

    allowed_body_fields = {
        "text",
        "html",
    }

    unknown_fields = (
        set(raw_body) - allowed_body_fields
    )

    if unknown_fields:
        names = ", ".join(
            sorted(unknown_fields)
        )

        raise TemplateValidationError(
            f"Template body contains unknown "
            f"fields: {names}"
        )

    text_body = raw_body.get(
        "text",
        "",
    )

    html_body = raw_body.get(
        "html",
        "",
    )

    if not isinstance(text_body, str):
        raise TemplateValidationError(
            "body.text must be a string"
        )

    if not isinstance(html_body, str):
        raise TemplateValidationError(
            "body.html must be a string"
        )

    if not text_body and not html_body:
        raise TemplateValidationError(
            "Template must contain a text or "
            "HTML body"
        )

    return TemplateBody(
        text=text_body,
        html=html_body,
    )


def _parse_headers(
    raw_headers: Any,
) -> dict[str, str]:
    if not isinstance(raw_headers, dict):
        raise TemplateValidationError(
            "headers must be a JSON object"
        )

    headers: dict[str, str] = {}

    for name, value in raw_headers.items():
        if (
            not isinstance(name, str)
            or not name.strip()
        ):
            raise TemplateValidationError(
                "Header names must be "
                "non-empty strings"
            )

        if not isinstance(value, str):
            raise TemplateValidationError(
                f"Header {name!r} must have "
                "a string value"
            )

        clean_name = name.strip()

        if ":" in clean_name:
            raise TemplateValidationError(
                f"Header name {clean_name!r} "
                "cannot contain a colon"
            )

        _validate_no_newlines(
            value=clean_name,
            field_name="Header name",
        )

        _validate_no_newlines(
            value=value,
            field_name=(
                f"Header {clean_name!r}"
            ),
        )

        headers[clean_name] = value

    return headers


def _parse_variables(
    raw_variables: Any,
) -> dict[
    str,
    TemplateVariableDefinition,
]:
    if not isinstance(raw_variables, dict):
        raise TemplateValidationError(
            "variables must be a JSON object"
        )

    if len(raw_variables) > MAX_VARIABLES:
        raise TemplateValidationError(
            f"A template can declare at most "
            f"{MAX_VARIABLES} variables"
        )

    definitions: dict[
        str,
        TemplateVariableDefinition,
    ] = {}

    for name, raw_definition in (
        raw_variables.items()
    ):
        if not isinstance(name, str):
            raise TemplateValidationError(
                "Variable names must be strings"
            )

        if not VARIABLE_NAME_PATTERN.fullmatch(
            name
        ):
            raise TemplateValidationError(
                f"Invalid variable name: {name!r}"
            )

        if not isinstance(
            raw_definition,
            dict,
        ):
            raise TemplateValidationError(
                f"Definition for variable "
                f"{name!r} must be an object"
            )

        allowed_definition_fields = {
            "type",
            "required",
            "allow_empty",
            "default",
            "format",
            "max_length",
            "sensitive",
        }

        unknown_fields = (
            set(raw_definition)
            - allowed_definition_fields
        )

        if unknown_fields:
            field_names = ", ".join(
                sorted(unknown_fields)
            )

            raise TemplateValidationError(
                f"Variable {name!r} contains "
                f"unknown fields: {field_names}"
            )

        raw_type = raw_definition.get(
            "type",
            "string",
        )

        try:
            variable_type = (
                TemplateVariableType(raw_type)
            )
        except ValueError as exc:
            supported = ", ".join(
                item.value
                for item in TemplateVariableType
            )

            raise TemplateValidationError(
                f"Variable {name!r} has "
                f"unsupported type {raw_type!r}. "
                f"Supported types: {supported}"
            ) from exc

        required = raw_definition.get(
            "required",
            True,
        )

        allow_empty = raw_definition.get(
            "allow_empty",
            False,
        )

        sensitive = raw_definition.get(
            "sensitive",
            False,
        )

        for field_name, field_value in (
            ("required", required),
            ("allow_empty", allow_empty),
            ("sensitive", sensitive),
        ):
            if not isinstance(
                field_value,
                bool,
            ):
                raise TemplateValidationError(
                    f"{name}.{field_name} must "
                    "be a boolean"
                )

        value_format = raw_definition.get(
            "format"
        )

        if (
            value_format is not None
            and not isinstance(
                value_format,
                str,
            )
        ):
            raise TemplateValidationError(
                f"{name}.format must be "
                "a string"
            )

        max_length = raw_definition.get(
            "max_length"
        )

        if max_length is not None:
            if (
                isinstance(max_length, bool)
                or not isinstance(
                    max_length,
                    int,
                )
            ):
                raise TemplateValidationError(
                    f"{name}.max_length must "
                    "be an integer"
                )

            if not (
                1
                <= max_length
                <= MAX_VARIABLE_LENGTH
            ):
                raise TemplateValidationError(
                    f"{name}.max_length must be "
                    f"between 1 and "
                    f"{MAX_VARIABLE_LENGTH}"
                )

        has_default = (
            "default" in raw_definition
        )

        default = raw_definition.get(
            "default"
        )

        if required and has_default:
            raise TemplateValidationError(
                f"Variable {name!r} cannot "
                "be required and also define "
                "a default"
            )

        if (
            not required
            and not has_default
            and not allow_empty
        ):
            raise TemplateValidationError(
                f"Optional variable {name!r} must either "
                "define a default or set allow_empty to true"
            )

        if has_default:
            _validate_default_value(
                variable_name=name,
                variable_type=variable_type,
                default=default,
                allow_empty=allow_empty,
                max_length=max_length,
            )

        definitions[name] = (
            TemplateVariableDefinition(
                type=variable_type,
                required=required,
                allow_empty=allow_empty,
                default=default,
                format=value_format,
                max_length=max_length,
                sensitive=sensitive,
            )
        )

    return definitions


def _validate_default_value(
    *,
    variable_name: str,
    variable_type: TemplateVariableType,
    default: Any,
    allow_empty: bool,
    max_length: int | None,
) -> None:
    if default is None:
        return

    if variable_type == TemplateVariableType.STRING:
        if not isinstance(default, str):
            raise TemplateValidationError(
                f"Default for variable "
                f"{variable_name!r} must be "
                "a string"
            )

        if not allow_empty and not default:
            raise TemplateValidationError(
                f"Default for variable "
                f"{variable_name!r} cannot "
                "be empty"
            )

        if (
            max_length is not None
            and len(default) > max_length
        ):
            raise TemplateValidationError(
                f"Default for variable "
                f"{variable_name!r} exceeds "
                f"maximum length of {max_length}"
            )

    elif (
        variable_type
        == TemplateVariableType.INTEGER
    ):
        if (
            isinstance(default, bool)
            or not isinstance(default, int)
        ):
            raise TemplateValidationError(
                f"Default for variable "
                f"{variable_name!r} must be "
                "an integer"
            )

    elif (
        variable_type
        == TemplateVariableType.NUMBER
    ):
        if (
            isinstance(default, bool)
            or not isinstance(
                default,
                (int, float),
            )
        ):
            raise TemplateValidationError(
                f"Default for variable "
                f"{variable_name!r} must be "
                "a number"
            )

    elif (
        variable_type
        == TemplateVariableType.BOOLEAN
    ):
        if not isinstance(default, bool):
            raise TemplateValidationError(
                f"Default for variable "
                f"{variable_name!r} must be "
                "a boolean"
            )

    elif variable_type in {
        TemplateVariableType.DATE,
        TemplateVariableType.DATETIME,
    }:
        if not isinstance(default, str):
            raise TemplateValidationError(
                f"JSON default for variable "
                f"{variable_name!r} must be "
                "a string for date and "
                "datetime types"
            )


def _extract_placeholders(
    template_text: str,
) -> set[str]:
    placeholders: set[str] = set()

    for match in Template.pattern.finditer(template_text):
        invalid = match.group("invalid")

        if invalid is not None:
            raise TemplateValidationError(
                "Invalid template placeholder "
                f"syntax near position {match.start()}"
            )

        name = (
            match.group("named")
            or match.group("braced")
        )

        if name:
            placeholders.add(name)

    return placeholders


def _validate_template_placeholders(
    template: EmailTemplate,
) -> None:
    used_variables: set[str] = set()

    used_variables.update(
        _extract_placeholders(template.subject)
    )

    used_variables.update(
        _extract_placeholders(template.body.text)
    )

    used_variables.update(
        _extract_placeholders(template.body.html)
    )

    for header_name, header_value in template.headers.items():
        try:
            used_variables.update(
                _extract_placeholders(header_value)
            )
        except TemplateValidationError as exc:
            raise TemplateValidationError(
                f"Invalid placeholder in header "
                f"{header_name!r}: {exc}"
            ) from exc

    declared_variables = set(template.variables)

    undeclared = used_variables - declared_variables

    if undeclared:
        names = ", ".join(sorted(undeclared))

        raise TemplateValidationError(
            f"Template uses undeclared variables: {names}"
        )

    unused = declared_variables - used_variables

    if unused:
        names = ", ".join(sorted(unused))

        raise TemplateValidationError(
            f"Template declares unused variables: {names}"
        )


def _validate_no_newlines(
    *,
    value: str,
    field_name: str,
) -> None:
    if "\r" in value or "\n" in value:
        raise TemplateValidationError(
            f"{field_name} cannot contain "
            "newline characters"
        )