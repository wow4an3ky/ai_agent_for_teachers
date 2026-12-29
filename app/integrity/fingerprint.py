"""Отпечатки (winnowing, как в MOSS) и сравнение работ. Чистые функции."""

import hashlib
import re
from dataclasses import dataclass, field

from app.integrity.normalize import Token, python_tokens

NORMALIZER_VERSION = 1
MAX_RANGES = 20
RANGE_GAP = 3


def _hash(items: list[str]) -> int:
    digest = hashlib.blake2b("\x1f".join(items).encode("utf-8"), digest_size=7).digest()
    return int.from_bytes(digest, "big")


def winnow(tokens: list[Token], k: int, w: int, path: str) -> dict[int, str]:
    """Отпечаток -> позиция 'файл:строка' первого вхождения."""
    n = len(tokens) - k + 1
    if n <= 0:
        return {}
    hashes = [_hash([t.text for t in tokens[i:i + k]]) for i in range(n)]
    result: dict[int, str] = {}
    windows = range(max(1, n - w + 1))
    for i in windows:
        window = hashes[i:i + w]
        smallest = min(window)
        pos = i + max(j for j, h in enumerate(window) if h == smallest)  # самый правый минимум
        result.setdefault(smallest, f"{path}:{tokens[pos].line}")
    return result


@dataclass
class Fingerprint:
    items: dict[int, str] = field(default_factory=dict)
    tokens: int = 0

    def __len__(self) -> int:
        return len(self.items)

    def to_json(self) -> list[list]:
        return [[h, pos] for h, pos in self.items.items()]

    @classmethod
    def from_json(cls, data: list[list], tokens: int = 0) -> "Fingerprint":
        return cls({int(h): str(pos) for h, pos in data}, tokens)

    def minus(self, other: "Fingerprint") -> "Fingerprint":
        return Fingerprint({h: p for h, p in self.items.items() if h not in other.items},
                           self.tokens)


def fingerprint_code(files: dict[str, str], k: int = 6, w: int = 5) -> Fingerprint:
    fp = Fingerprint()
    for path in sorted(files):
        tokens = python_tokens(files[path])
        fp.tokens += len(tokens)
        for h, pos in winnow(tokens, k, w, path).items():
            fp.items.setdefault(h, pos)
    return fp


_WORD = re.compile(r"\w+", re.UNICODE)


def text_words(text: str) -> list[Token]:
    words: list[Token] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        words.extend(Token(m.group(0).lower(), lineno) for m in _WORD.finditer(line))
    return words


def fingerprint_text(text: str, k: int = 5, w: int = 4) -> Fingerprint:
    words = text_words(text)
    return Fingerprint(winnow(words, k, w, "text"), len(words))


@dataclass
class Comparison:
    shared: int
    containment: float  # доля меньшего набора, найденная в большем
    jaccard: float
    ranges_a: dict[str, list[list[int]]]
    ranges_b: dict[str, list[list[int]]]


def _ranges(positions: list[str]) -> dict[str, list[list[int]]]:
    by_path: dict[str, list[int]] = {}
    for pos in positions:
        path, _, line = pos.rpartition(":")
        by_path.setdefault(path, []).append(int(line))
    out: dict[str, list[list[int]]] = {}
    for path, lines in by_path.items():
        merged: list[list[int]] = []
        for line in sorted(set(lines)):
            if merged and line - merged[-1][1] <= RANGE_GAP:
                merged[-1][1] = line
            else:
                merged.append([line, line])
        out[path] = merged[:MAX_RANGES]
    return out


def compare(a: Fingerprint, b: Fingerprint) -> Comparison:
    shared = a.items.keys() & b.items.keys()
    smaller = min(len(a), len(b))
    union = len(a) + len(b) - len(shared)
    return Comparison(
        shared=len(shared),
        containment=len(shared) / smaller if smaller else 0.0,
        jaccard=len(shared) / union if union else 0.0,
        ranges_a=_ranges([a.items[h] for h in shared]),
        ranges_b=_ranges([b.items[h] for h in shared]),
    )
