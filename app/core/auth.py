"""Проверка HTTP Basic без зависимостей (чистая функция)."""

import base64
import binascii
import secrets


def check_basic_auth(header: str | None, user: str, password: str) -> bool:
    """True, если заголовок Authorization содержит верные логин и пароль."""
    if not header or not header.lower().startswith("basic "):
        return False
    try:
        decoded = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False
    given_user, _, given_password = decoded.partition(":")
    # оба сравнения выполняются всегда, чтобы время ответа не выдавало, что именно неверно
    user_ok = secrets.compare_digest(given_user.encode(), user.encode())
    pass_ok = secrets.compare_digest(given_password.encode(), password.encode())
    return user_ok and pass_ok
