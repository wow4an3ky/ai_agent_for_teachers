"""Вопросы для устной защиты по конкретным фрагментам кода студента (без LLM)."""

import ast

GENERIC = [
    {"question": "Опишите своими словами алгоритм решения: с чего он начинается и чем заканчивается?",
     "file": None, "lines": None, "kind": "generic"},
    {"question": "Какие граничные случаи вы проверяли (пустой ввод, большие числа, ошибки)?",
     "file": None, "lines": None, "kind": "generic"},
    {"question": "Как вы проверяли, что программа работает правильно?",
     "file": None, "lines": None, "kind": "generic"},
]


def _span(node: ast.AST) -> list[int]:
    start = getattr(node, "lineno", 1)
    return [start, getattr(node, "end_lineno", start) or start]


def _calls_itself(fn: ast.FunctionDef) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == fn.name
               for n in ast.walk(fn))


def generate_questions(files: dict[str, str], n: int = 5) -> list[dict]:
    """Детерминированный набор из 3–5 вопросов: сначала по коду, остаток — общие."""
    funcs, loops, branches, tries, containers, recursive = [], [], [], [], [], []
    for path in sorted(files):
        try:
            tree = ast.parse(files[path])
        except (SyntaxError, ValueError, RecursionError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                (recursive if _calls_itself(node) else funcs).append((path, node))
            elif isinstance(node, ast.For | ast.While):
                loops.append((path, node))
            elif isinstance(node, ast.If):
                branches.append((path, node))
            elif isinstance(node, ast.Try):
                tries.append((path, node))
            elif isinstance(node, ast.Dict | ast.Set | ast.DictComp | ast.SetComp):
                containers.append((path, node))

    def size(item):
        return -(_span(item[1])[1] - _span(item[1])[0])

    questions: list[dict] = []

    def add(kind: str, path: str, node: ast.AST, text: str) -> None:
        questions.append({"question": text, "file": path, "lines": _span(node), "kind": kind})

    for path, fn in sorted(recursive, key=size)[:1]:
        add("recursion", path, fn,
            f"Функция «{fn.name}» вызывает сама себя. Почему рекурсия когда-нибудь завершается?")
    for path, fn in sorted(funcs, key=size)[:1]:
        a, b = _span(fn)
        add("function", path, fn,
            f"Объясните, что делает функция «{fn.name}» (строки {a}–{b}) и зачем нужен каждый шаг.")
    for path, loop in sorted(loops, key=size)[:1]:
        kind = "for" if isinstance(loop, ast.For) else "while"
        add("loop", path, loop,
            f"Что происходит в цикле {kind} на строке {_span(loop)[0]}? Сколько раз он выполнится "
            "и что будет при пустых входных данных?")
    for path, br in sorted(branches, key=size)[:1]:
        add("branch", path, br,
            f"Почему на строке {_span(br)[0]} стоит именно такое условие? Что произойдёт, "
            "если оно не выполнится?")
    for path, t in tries[:1]:
        add("exceptions", path, t,
            f"Какие ошибки вы ожидаете на строке {_span(t)[0]} и почему обрабатываете их именно так?")
    for path, c in containers[:1]:
        add("container", path, c,
            f"Зачем на строке {_span(c)[0]} используется словарь или множество, а не список?")

    for extra in GENERIC:
        if len(questions) >= 3:
            break
        questions.append(dict(extra))
    return questions[:n]
