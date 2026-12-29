"""Коды заданий в теме письма: «LAB-01 Иванов», «lab 01», «ДЗ_3» и т. п."""

import re
from collections.abc import Iterable


def normalize_code(value: str) -> str:
    """Верхний регистр, пробелы и подчёркивания заменяются на дефис."""
    return re.sub(r"[\s_]+", "-", value.strip().upper())


def match_codes(subject: str, codes: Iterable[str]) -> list[str]:
    """Возвращает коды, найденные в теме как отдельные «слова».

    LAB-01 не находится внутри LAB-010 или XLAB-01. Если найдены и LAB-01, и LAB-01-2,
    более короткий код отбрасывается как часть более длинного.
    """
    text = normalize_code(subject)
    found: list[str] = []
    for code in {normalize_code(c) for c in codes if c}:
        if re.search(rf"(?<!\w){re.escape(code)}(?!\w)", text):
            found.append(code)
    return sorted(c for c in found if not any(c != d and c in d for d in found))
