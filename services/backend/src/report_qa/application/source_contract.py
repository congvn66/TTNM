"""Validators for shared multi-format source DTOs.

The JSON Schema files are the contract source. Validation is applied to bounded
API pages and answer context, not to every block while initially parsing a
large document.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib.resources import files
from typing import Any, Mapping

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource


_SCHEMA_FILES = {
    "source_region": "source-region-v1.schema.json",
    "source_citation": "source-citation-v1.schema.json",
    "document_representation": "document-representation-v1.schema.json",
}


@lru_cache(maxsize=1)
def _validators() -> dict[str, Draft202012Validator]:
    schemas = {
        name: json.loads(files("report_qa.resources").joinpath(file_name).read_text(encoding="utf-8"))
        for name, file_name in _SCHEMA_FILES.items()
    }
    registry = Registry()
    for schema in schemas.values():
        registry = registry.with_resource(schema["$id"], Resource.from_contents(schema))
    return {
        name: Draft202012Validator(schema, registry=registry, format_checker=FormatChecker())
        for name, schema in schemas.items()
    }


def _validate(name: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    _validators()[name].validate(payload)
    return dict(payload)


def validate_source_region(payload: Mapping[str, Any]) -> dict[str, Any]:
    return _validate("source_region", payload)


def validate_source_citation(payload: Mapping[str, Any]) -> dict[str, Any]:
    return _validate("source_citation", payload)


def validate_document_representation(payload: Mapping[str, Any]) -> dict[str, Any]:
    return _validate("document_representation", payload)


__all__ = [
    "validate_document_representation",
    "validate_source_citation",
    "validate_source_region",
]
