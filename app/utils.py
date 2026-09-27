import json
from pathlib import Path
from typing import Any


def load(path: str | Path) -> Any:
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)


def parse_int(value: object, *, default: int | None = None) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        if default is not None:
            return default
        raise ValueError(f"cannot parse integer from {value!r}") from exc
