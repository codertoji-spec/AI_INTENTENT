"""YAML reading and writing that keeps comments and never leaves partial files."""

import io
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from ruamel.yaml.nodes import ScalarNode
from ruamel.yaml.representer import RoundTripRepresenter
from ruamel.yaml.scalarfloat import ScalarFloat
from ruamel.yaml.scalarstring import DoubleQuotedScalarString, ScalarString

from intentc.paths import StoreError

M = TypeVar("M", bound=BaseModel)


class _Representer(RoundTripRepresenter):
    def represent_null(self, data: Any) -> ScalarNode:
        return self.represent_scalar("tag:yaml.org,2002:null", "null")

    def represent_exact_float(self, data: ScalarFloat) -> ScalarNode:
        # ruamel's own version keeps the written format but can change the last digit.
        return self.represent_float(float(data))

    def represent_text(self, data: str) -> ScalarNode:
        # Unicode line breaks are lost unless quoted and escaped.
        style = '"' if re.search("[\x85\u2028\u2029]", data) else None
        return self.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Representer.add_representer(str, _Representer.represent_text)
_Representer.add_representer(type(None), _Representer.represent_null)
_Representer.add_representer(ScalarFloat, _Representer.represent_exact_float)


def _yaml() -> YAML:
    yaml = YAML()
    yaml.Representer = _Representer
    yaml.preserve_quotes = True
    yaml.width = 4096  # keep long statements on one line
    return yaml


def atomic_write(path: Path, text: str) -> None:
    """Write via a temp file in the same folder, so readers never see half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with tmp.open("x", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if path.exists():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read_mapping(path: Path) -> dict[str, Any]:
    try:
        data = _yaml().load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, YAMLError) as exc:
        raise StoreError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise StoreError(f"Cannot read {path}: expected a YAML mapping")
    return data


def _merge(target: dict[str, Any], new: dict[str, Any]) -> None:
    """Update target in place; untouched keys keep their comments and quoting."""
    for key in [k for k in target if k not in new]:
        del target[key]
    for key, value in new.items():
        old = target.get(key)
        if isinstance(old, dict) and isinstance(value, dict):
            _merge(old, value)
        elif key not in target or old != value:
            if isinstance(old, ScalarString) and isinstance(value, str):
                # ruamel would reuse the old quote style, which may not fit the new text.
                value = DoubleQuotedScalarString(value)
            target[key] = value


def load_model(path: Path, model: type[M]) -> M:
    data = _read_mapping(path)
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise StoreError(f"Invalid {model.__name__} in {path}: {exc}") from exc


def save_model(path: Path, item: BaseModel) -> None:
    """Write a model, preserving comments if the file already exists."""
    new = item.model_dump(mode="json")
    data = new
    if path.exists():
        data = _read_mapping(path)
        _merge(data, new)
    buffer = io.StringIO()
    _yaml().dump(data, buffer)
    atomic_write(path, buffer.getvalue())
