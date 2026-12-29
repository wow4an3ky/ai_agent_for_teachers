"""Строит ER-диаграмму (Mermaid) по моделям SQLAlchemy, не подключаясь к базе.

    python scripts/gen_er_diagram.py > docs/ER.md
"""

import ast
from pathlib import Path

MODELS = Path(__file__).resolve().parent.parent / "app" / "database" / "models"
TYPE_MAP = {"int": "int", "str": "string", "float": "float", "bool": "bool", "datetime": "datetime",
            "dict": "json", "list": "json"}


def _type_of(annotation: ast.expr) -> str:
    text = ast.unparse(annotation)
    inner = text[text.index("[") + 1: text.rindex("]")] if "[" in text else text
    first = inner.split("|")[0].strip().split("[")[0]
    return TYPE_MAP.get(first, "string")


def _foreign_keys(call: ast.Call) -> list[str]:
    found = []
    for node in ast.walk(call):
        if (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "ForeignKey"
                and node.args and isinstance(node.args[0], ast.Constant)):
            found.append(node.args[0].value.split(".")[0])
    return found


def collect() -> dict[str, list[tuple[str, str, bool, str | None]]]:
    tables: dict[str, list] = {}
    for path in sorted(MODELS.glob("*.py")):
        for cls in [n for n in ast.parse(path.read_text(encoding="utf-8")).body
                    if isinstance(n, ast.ClassDef)]:
            table = next((s.value.value for s in cls.body if isinstance(s, ast.Assign)
                          and getattr(s.targets[0], "id", "") == "__tablename__"), None)
            if not table:
                continue
            cols = []
            for stmt in cls.body:
                if (isinstance(stmt, ast.AnnAssign) and isinstance(stmt.value, ast.Call)
                        and getattr(stmt.value.func, "id", "") == "mapped_column"):
                    name = stmt.target.id
                    fks = _foreign_keys(stmt.value)
                    is_pk = any(k.arg == "primary_key" for k in stmt.value.keywords)
                    cols.append((name, _type_of(stmt.annotation), is_pk, fks[0] if fks else None))
            tables[table] = cols
    return tables


def render() -> str:
    tables = collect()
    out = ["# ER-диаграмма", "", "Создана автоматически: `python scripts/gen_er_diagram.py`.", "",
           "```mermaid", "erDiagram"]
    for table, cols in tables.items():
        for name, _t, _pk, ref in cols:
            if ref in tables:
                out.append(f'    {ref} ||--o{{ {table} : "{name}"')
    for table, cols in tables.items():
        out.append(f"    {table} {{")
        for name, col_type, is_pk, ref in cols:
            mark = " PK" if is_pk else (" FK" if ref else "")
            out.append(f"        {col_type} {name}{mark}")
        out.append("    }")
    out += ["```", ""]
    return "\n".join(out)


if __name__ == "__main__":
    print(render())
