"""Человекочитаемое представление значений метрик. Чистый модуль без зависимостей: используется и движком, и вебом."""
from __future__ import annotations

from typing import Any


def fmt_value(value: Any, unit: str = "", display: str = "plain") -> str:
    if value is None:
        return "нет данных"
    if display == "bool" or isinstance(value, bool):
        return "да" if value else "нет"
    if display == "license":
        return {0.0: "нет", 0.7: "есть, но текст не распознан", 1.0: "есть, распознана"}.get(round(float(value), 1), str(value))
    if display == "percent":
        return f"{float(value) * 100:.0f}% {unit}".strip()
    if display == "days":
        days = float(value)
        return "сегодня" if days < 1 else f"{days:.0f} дн. назад" if days < 365 else f"{days / 365:.1f} года назад"
    if display == "ratio":
        return f"{float(value):.2f}".rstrip("0").rstrip(".")
    if isinstance(value, float):
        text = f"{value:.0f}" if abs(value) >= 100 else f"{value:.1f}".rstrip("0").rstrip(".") if abs(value) >= 1 else f"{value:.2f}".rstrip("0").rstrip(".")
    else:
        text = str(value)
    return f"{text} {unit}".strip()
