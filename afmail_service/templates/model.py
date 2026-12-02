from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class TemplateVariableType(StrEnum):
    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"


@dataclass(frozen=True, slots=True)
class TemplateVariableDefinition:
    type: TemplateVariableType
    required: bool = True
    allow_empty: bool = False
    default: Any | None = None
    format: str | None = None
    max_length: int | None = None
    sensitive: bool = False


@dataclass(frozen=True, slots=True)
class TemplateBody:
    text: str
    html: str


@dataclass(frozen=True, slots=True)
class EmailTemplate:
    version: int
    id: str
    description: str
    locale: str
    variables: dict[
        str,
        TemplateVariableDefinition,
    ]
    subject: str
    body: TemplateBody
    headers: dict[str, str] = field(
        default_factory=dict
    )
    metadata: dict[str, Any] = field(
        default_factory=dict
    )