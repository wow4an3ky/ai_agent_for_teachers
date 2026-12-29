"""Одноразовая авторизация Gmail: откроет браузер и сохранит токен.

Запуск из корня проекта:  python scripts/gmail_auth.py
"""

from app.integrations.gmail.auth import build_service, run_oauth_flow

if __name__ == "__main__":
    token_path = run_oauth_flow()
    print(f"Токен сохранён: {token_path}")
    profile = build_service().users().getProfile(userId="me").execute()
    print(f"Подключён ящик: {profile['emailAddress']}")
