"""Форматирование отчётов: CSV и HTML. Чистые функции."""

import csv
import io
from html import escape

CSV_HEADERS = [
    "Студент", "Email", "Попыток", "Статус", "Опоздание, мин", "Тесты", "Автооценка",
    "Решение преподавателя", "Итог", "Добросовестность",
]
STATE_LABELS = {
    "none": "—", "auto": "авто (не проверено)", "approved": "подтверждено",
    "overridden": "исправлено преподавателем", "rejected": "не засчитано",
}
INTEGRITY_LABELS = {
    "none": "—", "pending": "требует проверки", "confirmed": "подтверждено",
    "dismissed": "отклонено", "oral_defense": "устная защита",
}
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def safe_csv_cell(value) -> str:
    """Защита от формул в Excel: ячейка, начинающаяся с = + - @, получает апостроф."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


def _num(value) -> str:
    return "" if value is None else f"{value:g}"


def gradebook_csv(rows: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(CSV_HEADERS)
    for r in rows:
        tests = f"{r['tests_passed']}/{r['tests_total']}" if r.get("tests_total") else ""
        writer.writerow([
            safe_csv_cell(r["full_name"]), safe_csv_cell(r["email"]), r["attempts"],
            safe_csv_cell(r["status_label"]), r.get("late_minutes") or "", tests,
            _num(r["auto_score"]), STATE_LABELS.get(r["grade_state"], ""),
            _num(r["final_score"]), INTEGRITY_LABELS.get(r["integrity_state"], ""),
        ])
    return out.getvalue()


PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><style>
body{{font-family:system-ui,sans-serif;margin:24px;color:#1f2933}}
table{{border-collapse:collapse;width:100%;font-size:14px}}
th,td{{border:1px solid #d5dbe1;padding:6px 10px;text-align:left}}
th{{background:#f0f3f6}} .num{{text-align:right}} .warn{{background:#fff4e5}}
.bad{{background:#fdecea}} .ok{{background:#e8f5e9}} a{{color:#0b5cad}}
.muted{{color:#6b7785}}</style></head><body>{body}</body></html>"""


def page(title: str, body: str) -> str:
    return PAGE.format(title=escape(title), body=body)


def gradebook_html(assignment_title: str, group_name: str, rows: list[dict], summary: dict) -> str:
    head = "".join(f"<th>{escape(h)}</th>" for h in CSV_HEADERS)
    body_rows = []
    for r in rows:
        css = "bad" if r["integrity_state"] in ("pending", "confirmed") else (
            "warn" if r["status_label"] not in ("registered", "—", "нет сдачи") else "")
        tests = f"{r['tests_passed']}/{r['tests_total']}" if r.get("tests_total") else ""
        cells = [
            escape(r["full_name"]), escape(r["email"]), str(r["attempts"]),
            escape(r["status_label"]), str(r.get("late_minutes") or ""), tests,
            _num(r["auto_score"]), escape(STATE_LABELS.get(r["grade_state"], "")),
            _num(r["final_score"]), escape(INTEGRITY_LABELS.get(r["integrity_state"], "")),
        ]
        body_rows.append(f'<tr class="{css}">' + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    avg = summary.get("average_final")
    info = (f"Сдали: {summary['submitted']} из {summary['students']}; "
            f"средний итоговый балл: {_num(round(avg, 2)) if avg is not None else '—'}; "
            f"требуют проверки добросовестности: {summary['integrity_pending']}")
    return page(
        f"Ведомость: {assignment_title}",
        f"<p><a href='/reports'>← все задания</a></p><h1>{escape(assignment_title)}</h1>"
        f"<p class='muted'>Группа: {escape(group_name)}. {escape(info)}.</p>"
        f"<p><a href='/assignments/{summary['assignment_id']}/gradebook.csv'>Скачать CSV</a></p>"
        f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body_rows)}</tbody></table>",
    )
