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


class TemplateVariableProcessor:
    def prepare(
        self,
        template: EmailTemplate,
        supplied_variables: Mapping[str, Any],
    ) -> dict[str, str]:
        expected = set(template.variables)
        supplied = set(supplied_variables)

        unexpected = supplied - expected

        if unexpected:
            names = ", ".join(
                sorted(unexpected)
            )

            raise TemplateVariableError(
                f"Unexpected template variables: "
                f"{names}"
            )

        result: dict[str, str] = {}

        for name, definition in (
            template.variables.items()
        ):
            if name in supplied_variables:
                value = supplied_variables[name]
            elif definition.default is not None:
                value = definition.default
            elif definition.required:
                raise TemplateVariableError(
                    f"Missing required template "
                    f"variable: {name}"
                )
            else:
                value = ""

            result[name] = self._format_value(
                name=name,
                value=value,
                definition=definition,
            )

        return result

    def _format_value(
        self,
        *,
        name: str,
        value: Any,
        definition: TemplateVariableDefinition,
    ) -> str:
        variable_type = definition.type

        if value is None:
            if definition.required:
                raise TemplateVariableError(
                    f"Variable {name!r} cannot be null"
                )

            return ""

        if variable_type == TemplateVariableType.STRING:
            rendered = self._format_string(
                name,
                value,
            )

        elif (
            variable_type
            == TemplateVariableType.INTEGER
        ):
            rendered = self._format_integer(
                name,
                value,
            )

        elif (
            variable_type
            == TemplateVariableType.NUMBER
        ):
            rendered = self._format_number(
                name,
                value,
            )

        elif (
            variable_type
            == TemplateVariableType.BOOLEAN
        ):
            rendered = self._format_boolean(
                name,
                value,
            )

        elif (
            variable_type
            == TemplateVariableType.DATE
        ):
            rendered = self._format_date(
                name,
                value,
                definition.format,
            )

        elif (
            variable_type
            == TemplateVariableType.DATETIME
        ):
            rendered = self._format_datetime(
                name,
                value,
                definition.format,
            )

        else:
            raise TemplateVariableError(
                f"Unsupported type for variable "
                f"{name!r}: {variable_type}"
            )

        if not definition.allow_empty and not rendered:
            raise TemplateVariableError(
                f"Variable {name!r} cannot be empty"
            )

        if (
            definition.max_length is not None
            and len(rendered) > definition.max_length
        ):
            raise TemplateVariableError(
                f"Variable {name!r} exceeds maximum "
                f"length of {definition.max_length}"
            )

        return rendered

    @staticmethod
    def _format_string(
        name: str,
        value: Any,
    ) -> str:
        if not isinstance(value, str):
            raise TemplateVariableError(
                f"Variable {name!r} must be a string"
            )

        return value

    @staticmethod
    def _format_integer(
        name: str,
        value: Any,
    ) -> str:
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
        ):
            raise TemplateVariableError(
                f"Variable {name!r} must be "
                "an integer"
            )

        return str(value)

    @staticmethod
    def _format_number(
        name: str,
        value: Any,
    ) -> str:
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
        ):
            raise TemplateVariableError(
                f"Variable {name!r} must be "
                "a number"
            )

        return str(value)

    @staticmethod
    def _format_boolean(
        name: str,
        value: Any,
    ) -> str:
        if not isinstance(value, bool):
            raise TemplateVariableError(
                f"Variable {name!r} must be "
                "a boolean"
            )

        return "true" if value else "false"

    @staticmethod
    def _format_date(
        name: str,
        value: Any,
        value_format: str | None,
    ) -> str:
        if isinstance(value, str):
            try:
                value = date.fromisoformat(value)
            except ValueError as exc:
                raise TemplateVariableError(
                    f"Variable {name!r} must contain "
                    "an ISO date in YYYY-MM-DD format"
                ) from exc

        if (
            not isinstance(value, date)
            or isinstance(value, datetime)
        ):
            raise TemplateVariableError(
                f"Variable {name!r} must be a date"
            )

        return value.strftime(
            value_format or DEFAULT_DATE_FORMAT
        )

    @staticmethod
    def _format_datetime(
        name: str,
        value: Any,
        value_format: str | None,
    ) -> str:
        if isinstance(value, str):
            try:
                value = datetime.fromisoformat(value)
            except ValueError as exc:
                raise TemplateVariableError(
                    f"Variable {name!r} must contain "
                    "an ISO datetime"
                ) from exc
    
        if not isinstance(value, datetime):
            raise TemplateVariableError(
                f"Variable {name!r} must be a datetime"
            )
    
        return value.strftime(
            value_format
            or DEFAULT_DATETIME_FORMAT
        )