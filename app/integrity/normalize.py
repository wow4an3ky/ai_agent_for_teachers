"""Приведение Python-кода к нормальной форме: переименование переменных, смена литералов,
удаление комментариев и docstring не меняют результат."""

import ast
import builtins
import io
import keyword
import tokenize
from dataclasses import dataclass

BUILTINS = set(dir(builtins))
SKIP_NODES = (ast.Load, ast.Store, ast.Del)


@dataclass
class Token:
    text: str
    line: int


def _is_string_statement(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


def _constant_token(value) -> str:
    if value is None:
        return "NONE"
    if value is Ellipsis:
        return "ELLIPSIS"
    if isinstance(value, bool):
        return "BOOL"
    if isinstance(value, int | float | complex):
        return "NUM"
    if isinstance(value, str):
        return "STR"
    return "BYTES"


def _node_token(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return f"B:{node.id}" if node.id in BUILTINS else "ID"
    if isinstance(node, ast.arg):
        return "ID"
    if isinstance(node, ast.Attribute):
        return "ATTR"
    if isinstance(node, ast.Constant):
        return _constant_token(node.value)
    if isinstance(node, ast.JoinedStr):
        return "FSTR"
    if isinstance(node, ast.keyword):
        return "KW"
    if isinstance(node, ast.alias):
        return "ALIAS"
    return type(node).__name__


def _ast_tokens(tree: ast.AST) -> list[Token]:
    tokens: list[Token] = []
    stack: list[tuple[ast.AST, int]] = [(tree, 1)]
    while stack:
        node, parent_line = stack.pop()
        if isinstance(node, SKIP_NODES) or _is_string_statement(node):
            continue
        line = getattr(node, "lineno", parent_line)
        if not isinstance(node, ast.Module):
            tokens.append(Token(_node_token(node), line))
        if isinstance(node, ast.JoinedStr):
            continue  # внутренности f-строк не нужны
        for child in reversed(list(ast.iter_child_nodes(node))):
            stack.append((child, line))
    return tokens


def _fallback_tokens(source: str) -> list[Token]:
    """Если код не разбирается (синтаксическая ошибка), используем токены языка."""
    tokens: list[Token] = []
    skip = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
            tokenize.ENCODING, tokenize.ENDMARKER}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if tok.type in skip:
                continue
            if tok.type == tokenize.NAME:
                text = tok.string if keyword.iskeyword(tok.string) else (
                    f"B:{tok.string}" if tok.string in BUILTINS else "ID")
            elif tok.type == tokenize.NUMBER:
                text = "NUM"
            elif tok.type == tokenize.STRING:
                text = "STR"
            else:
                text = tok.string
            tokens.append(Token(text, tok.start[0]))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    return tokens


def python_tokens(source: str) -> list[Token]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return _fallback_tokens(source)
    return _ast_tokens(tree)
