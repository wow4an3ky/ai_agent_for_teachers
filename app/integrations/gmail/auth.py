"""OAuth для Gmail. Библиотеки Google импортируются лениво: тесты работают и без них."""

from pathlib import Path

from app.core.config import get_settings

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


class CredentialsMissing(RuntimeError):
    pass


def load_credentials():
    path = Path(get_settings().gmail_token_file)
    if not path.exists():
        raise CredentialsMissing("Токен Gmail не найден. Выполните: python scripts/gmail_auth.py")

    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = Credentials.from_authorized_user_file(str(path), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as exc:  # токен отозван или истёк
                raise CredentialsMissing(
                    "Не удалось обновить токен Gmail. Выполните: python scripts/gmail_auth.py"
                ) from exc
            path.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise CredentialsMissing("Токен Gmail недействителен. Выполните: python scripts/gmail_auth.py")
    return creds


def run_oauth_flow() -> Path:
    """Открывает браузер для входа и сохраняет токен. Запускается вручную один раз."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    settings = get_settings()
    creds_path = Path(settings.gmail_credentials_file)
    if not creds_path.exists():
        raise FileNotFoundError(f"Не найден файл {creds_path}. Скачайте его из Google Cloud Console.")
    flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), SCOPES)
    creds = flow.run_local_server(port=0)
    token_path = Path(settings.gmail_token_file)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    return token_path


def build_service():
    from googleapiclient.discovery import build

    return build("gmail", "v1", credentials=load_credentials(), cache_discovery=False)
