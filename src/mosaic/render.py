"""Stable human- and machine-readable renderers."""

from __future__ import annotations

import json
import re
from typing import Any


SAFE_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")


def to_json(value: Any) -> str:
    return json.dumps(
        value, ensure_ascii=False, indent=2, sort_keys=False, allow_nan=False
    )


def _scalar(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def _key(value: Any) -> str:
    text = str(value)
    return text if SAFE_KEY.fullmatch(text) else json.dumps(text, ensure_ascii=False)


def _yaml_lines(value: Any, indent: int) -> list[str]:
    prefix = " " * indent
    if isinstance(value, dict):
        if not value:
            return [prefix + "{}"]
        lines: list[str] = []
        for key, item in value.items():
            rendered_key = _key(key)
            if isinstance(item, (dict, list)) and item:
                lines.append(f"{prefix}{rendered_key}:")
                lines.extend(_yaml_lines(item, indent + 2))
            elif isinstance(item, dict):
                lines.append(f"{prefix}{rendered_key}: {{}}")
            elif isinstance(item, list):
                lines.append(f"{prefix}{rendered_key}: []")
            else:
                lines.append(f"{prefix}{rendered_key}: {_scalar(item)}")
        return lines
    if isinstance(value, list):
        if not value:
            return [prefix + "[]"]
        lines = []
        for item in value:
            if isinstance(item, (dict, list)) and item:
                lines.append(prefix + "-")
                lines.extend(_yaml_lines(item, indent + 2))
            elif isinstance(item, dict):
                lines.append(prefix + "- {}")
            elif isinstance(item, list):
                lines.append(prefix + "- []")
            else:
                lines.append(prefix + "- " + _scalar(item))
        return lines
    return [prefix + _scalar(value)]


def to_yaml(value: Any) -> str:
    """Render a conservative YAML subset without a runtime dependency."""

    return "\n".join(_yaml_lines(value, 0)) + "\n"


def render_state(state: dict[str, Any], *, format_name: str) -> str:
    packet = {"MOSAIC_CASE_STATE": state}
    if format_name == "json":
        return to_json(packet)
    if format_name == "yaml":
        return to_yaml(packet)
    raise ValueError(f"unsupported format: {format_name}")
