from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from app.core.auth import check_basic_auth
from app.core.config import get_settings

OPEN_PATHS = {"/health"}


class BasicAuthMiddleware(BaseHTTPMiddleware):
    """Если задан ADMIN_PASSWORD, все адреса (включая /docs и отчёты) требуют вход."""

    async def dispatch(self, request, call_next):
        settings = get_settings()
        if not settings.admin_password or request.url.path in OPEN_PATHS:
            return await call_next(request)
        if check_basic_auth(request.headers.get("authorization"), settings.admin_user,
                            settings.admin_password):
            return await call_next(request)
        return Response(
            "Требуется вход", status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="Academic AI Agent", charset="UTF-8"'},
        )
