from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from typing import Any

from .model import (
    EmailTemplate,
    TemplateVariableDefinition,
    TemplateVariableType,
)


class TemplateVariableError(ValueError):
    pass


DEFAULT_DATE_FORMAT = "%Y-%m-%d"
DEFAULT_DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def prepare_variables(
    template: EmailTemplate, supplied: Mapping[str, Any]
) -> dict[str, str]:
    unexpected = set(supplied) - set(template.variables)
    if unexpected:
        raise TemplateVariableError(
            f"Unexpected template variables: {', '.join(sorted(unexpected))}"
        )

    result: dict[str, str] = {}
    for name, definition in template.variables.items():
        if name in supplied:
            value = supplied[name]
        elif definition.default is not None:
            value = definition.default
        elif definition.required:
            raise TemplateVariableError(
                f"Missing required template variable: {name}"
            )
        else:
            value = ""
        result[name] = _format_value(name, value, definition)
    return result


def _format_value(
    name: str, value: Any, definition: TemplateVariableDefinition
) -> str:
    if value is None:
        if definition.required:
            raise TemplateVariableError(f"Variable {name!r} cannot be null")
        return ""

    kind = TemplateVariableType
    variable_type = definition.type

    if variable_type == kind.STRING:
        if not isinstance(value, str):
            raise TemplateVariableError(f"Variable {name!r} must be a string")
        rendered = value
    elif variable_type == kind.INTEGER:
        if not _is_int(value):
            raise TemplateVariableError(f"Variable {name!r} must be an integer")
        rendered = str(value)
    elif variable_type == kind.NUMBER:
        if not (_is_int(value) or isinstance(value, float)):
            raise TemplateVariableError(f"Variable {name!r} must be a number")
        rendered = str(value)
    elif variable_type == kind.BOOLEAN:
        if not isinstance(value, bool):
            raise TemplateVariableError(f"Variable {name!r} must be a boolean")
        rendered = "true" if value else "false"
    elif variable_type == kind.DATE:
        rendered = _format_date(name, value, definition.format)
    else:
        rendered = _format_datetime(name, value, definition.format)

    if not definition.allow_empty and not rendered:
        raise TemplateVariableError(f"Variable {name!r} cannot be empty")

    if definition.max_length is not None and len(rendered) > definition.max_length:
        raise TemplateVariableError(
            f"Variable {name!r} exceeds maximum length of {definition.max_length}"
        )

    return rendered


def _format_date(name: str, value: Any, value_format: str | None) -> str:
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError as exc:
            raise TemplateVariableError(
                f"Variable {name!r} must contain an ISO date in YYYY-MM-DD format"
            ) from exc

    if not isinstance(value, date) or isinstance(value, datetime):
        raise TemplateVariableError(f"Variable {name!r} must be a date")

    return value.strftime(value_format or DEFAULT_DATE_FORMAT)


def _format_datetime(name: str, value: Any, value_format: str | None) -> str:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError as exc:
            raise TemplateVariableError(
                f"Variable {name!r} must contain an ISO datetime"
            ) from exc

    if not isinstance(value, datetime):
        raise TemplateVariableError(f"Variable {name!r} must be a datetime")

    return value.strftime(value_format or DEFAULT_DATETIME_FORMAT)
