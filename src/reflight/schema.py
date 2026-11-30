"""Shared validation for scenario and packet YAML."""

from pathlib import Path
import re

import yaml


class ConfigError(ValueError):
    """Invalid Reflight configuration or input data."""


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise ConfigError(f"YAML keys must be strings (line {key_node.start_mark.line + 1})")
            if key in result:
                raise ConfigError(f"duplicate YAML key {key!r} (line {key_node.start_mark.line + 1})")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def read_yaml(path: Path):
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueLoader)
    except (OSError, UnicodeError, ValueError, yaml.YAMLError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc


def _mapping(value, where: str, required=(), allowed=None) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a mapping")
    missing = set(required) - value.keys()
    unknown = value.keys() - set(allowed) if allowed is not None else set()
    if missing:
        raise ConfigError(f"{where}: missing {', '.join(sorted(missing))}")
    if unknown:
        raise ConfigError(f"{where}: unknown {', '.join(sorted(unknown))}")
    return value


def _string(value, where: str) -> str:
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise ConfigError(f"{where} must be a nonempty string without control characters")
    return value


def peripheral(value, where: str) -> str:
    name = _string(value, where)
    if not re.fullmatch(r"sysbus(?:\.[A-Za-z_][A-Za-z0-9_]*)+", name):
        raise ConfigError(f"{where} must be a qualified Renode peripheral name under sysbus")
    return name


def output_name(value, where: str) -> str:
    name = _string(value, where)
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name) or name.endswith("."):
        raise ConfigError(f"{where} must be a simple output filename")
    if re.fullmatch(r"(?i:con|prn|aux|nul|com[1-9]|lpt[1-9])", name.split(".")[0]):
        raise ConfigError(f"{where} is a reserved filename")
    return name


def input_file(path: Path, where: str) -> Path:
    if not path.is_file():
        raise ConfigError(f"{where}: file not found: {path}")
    return path.resolve()
