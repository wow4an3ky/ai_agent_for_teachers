"""Проверка подлинности отправителя по заголовкам Authentication-Results (SPF/DKIM/DMARC).

Правило: VERIFIED, если dmarc=pass для домена From, либо одновременно
spf=pass и dkim=pass с доменами, согласованными с доменом From. Иначе FAILED.
Если доверенных заголовков с результатами нет — UNKNOWN.

Доверяем только заголовкам, добавленным нашим почтовым сервером (authserv-id из
TRUSTED_AUTHSERV_IDS). Заголовки, которые мог добавить отправитель, игнорируются.
"""

import re

from app.database.models.enums import EmailAuthStatus

TRUSTED_AUTHSERV_IDS = {"mx.google.com"}

_COMMENT_RE = re.compile(r"\([^)]*\)")
_CLAUSE_RE = re.compile(r"^\s*(spf|dkim|dmarc)\s*=\s*([a-z]+)(.*)$", re.I | re.S)
_PROP_RE = re.compile(r"([\w.\-]+)\s*=\s*([^\s;]+)")


def _domain(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip().strip('"').lower()
    return value.rsplit("@", 1)[-1] or None


def _aligned(a: str | None, b: str | None) -> bool:
    """Нестрогое (relaxed) совпадение: домены равны или один — поддомен другого."""
    if not a or not b:
        return False
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def _parse_header(header: str) -> list[dict] | None:
    """Возвращает список результатов методов или None, если заголовку нельзя доверять."""
    clauses = _COMMENT_RE.sub("", header).split(";")
    authserv = clauses[0].strip().split()
    if not authserv or authserv[0].lower() not in TRUSTED_AUTHSERV_IDS:
        return None
    results = []
    for clause in clauses[1:]:
        m = _CLAUSE_RE.match(clause)
        if not m:
            continue
        props = {k.lower(): v for k, v in _PROP_RE.findall(m.group(3))}
        results.append({"method": m.group(1).lower(), "result": m.group(2).lower(), "props": props})
    return results


def evaluate_sender_auth(headers: list[str], from_address: str) -> tuple[EmailAuthStatus, dict]:
    from_domain = _domain(from_address)
    results: list[dict] = []
    trusted = 0
    for header in headers:
        parsed = _parse_header(header)
        if parsed is None:
            continue
        trusted += 1
        results.extend(parsed)

    details = {"from_domain": from_domain, "trusted_headers": trusted, "results": results}
    if not results:
        return EmailAuthStatus.UNKNOWN, details

    def passed(method: str, domain_of) -> bool:
        return any(
            r["method"] == method
            and r["result"] == "pass"
            and _aligned(domain_of(r["props"]), from_domain)
            for r in results
        )

    dmarc_ok = passed("dmarc", lambda p: _domain(p.get("header.from")))
    spf_ok = passed("spf", lambda p: _domain(p.get("smtp.mailfrom")))
    dkim_ok = passed("dkim", lambda p: _domain(p.get("header.d") or p.get("header.i")))

    verified = dmarc_ok or (spf_ok and dkim_ok)
    details.update({"dmarc_ok": dmarc_ok, "spf_ok": spf_ok, "dkim_ok": dkim_ok})
    return (EmailAuthStatus.VERIFIED if verified else EmailAuthStatus.FAILED), details
