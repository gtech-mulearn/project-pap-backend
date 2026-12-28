"""Sign-in addresses (/staff/v1/auth/). Not part of the public read-only API.

    POST login                {login, password}        -> tokens, or {mfa_required, mfa_token}
    POST login/mfa            {mfa_token, code}        -> tokens (code: 6 digits or a recovery code)
    POST refresh              (refresh cookie)         -> new tokens; the cookie is replaced
    POST logout               ?everywhere=1            -> closes this session (or all of them)
    GET  me                                            -> who is signed in, roles, what is owed
    POST me/password          {current_password, new_password}
    POST me/mfa/enrol                                  -> {secret, otpauth_uri}
    POST me/mfa/confirm       {code}                   -> {recovery_codes} (shown once)

Tokens come back as {access, token_type, access_expires_at, session_expires_at, user}; the
refresh token is only ever in the `pap_refresh` cookie (httpOnly, Secure, path
/staff/v1/auth/). Browsers may call these only from PAP_AUTH_ALLOWED_ORIGINS (or the API's
own origin), with credentials.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from pap.accounts import service
from pap.accounts.authentication import StaffJWTAuthentication
from pap.accounts.constants import REFRESH_COOKIE, REFRESH_COOKIE_PATH
from pap.accounts.permissions import StaffOnly
from pap.accounts.principal import StaffPrincipal
from pap.accounts.throttles import AccountRateThrottle, RefreshRateThrottle, SignInRateThrottle
from pap.shared.constants import STAFF_ROLES
from pap.util.constants import NO_STORE
from pap.util.response import ApiError


def origin_allowed(request: Request) -> bool:
    """No Origin (not a browser), the API's own origin, or one listed in settings."""
    origin = request.headers.get("Origin")
    if not origin:
        return True
    own = f"{request.scheme}://{request.get_host()}"
    return origin == own or origin in settings.AUTH_ALLOWED_ORIGINS


def with_cors(request: Request, response: Response, methods: str) -> Response:
    """CORS with credentials for a listed origin only ("*" is never honoured here)."""
    response["Cache-Control"] = NO_STORE
    origin = request.headers.get("Origin")
    if origin and origin in settings.AUTH_ALLOWED_ORIGINS:
        response["Access-Control-Allow-Origin"] = origin
        response["Access-Control-Allow-Credentials"] = "true"
        response["Access-Control-Allow-Methods"] = methods
        response["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        response["Access-Control-Max-Age"] = "600"
        response["Vary"] = "Origin"
    return response


def _set_refresh(response: Response, signed_in: service.SignIn) -> None:
    tokens = signed_in.tokens
    if tokens is None:
        return
    response.set_cookie(
        REFRESH_COOKIE,
        tokens.refresh,
        expires=tokens.session_expires_at,
        path=REFRESH_COOKIE_PATH,
        secure=settings.AUTH_COOKIE_SECURE,
        httponly=True,
        samesite=settings.AUTH_COOKIE_SAMESITE,
    )


def _clear_refresh(response: Response) -> None:
    response.delete_cookie(
        REFRESH_COOKIE, path=REFRESH_COOKIE_PATH, samesite=settings.AUTH_COOKIE_SAMESITE
    )


def _answer(signed_in: service.SignIn) -> Response:
    if signed_in.tokens is None:
        return Response(
            {"signed_in": False, "mfa_required": True, "mfa_token": signed_in.mfa_token}
        )
    response = Response({"signed_in": True, **signed_in.tokens.describe(), "user": signed_in.user})
    _set_refresh(response, signed_in)
    return response


class _AuthView(APIView):
    authentication_classes = [StaffJWTAuthentication]
    permission_classes = [StaffOnly]
    methods = "GET, POST, OPTIONS"
    # About oneself: open to anyone signed in, even with no role, and while a password
    # change or 2FA setup is owed.
    allow_pending = True
    any_role = True
    read_roles: tuple[str, ...] = STAFF_ROLES
    write_roles: tuple[str, ...] = STAFF_ROLES

    def finalize_response(
        self, request: Request, response: Response, *args: Any, **kwargs: Any
    ) -> Response:
        response = super().finalize_response(request, response, *args, **kwargs)
        return with_cors(request, response, self.methods)

    def options(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return Response(status=204)

    def check_origin(self, request: Request) -> None:
        if not origin_allowed(request):
            raise ApiError(403, "origin_not_allowed", "Sign in from the staff console.")


class _PublicAuthView(_AuthView):
    """The sign-in steps themselves: no token needed (a stale one is ignored)."""

    authentication_classes: list[Any] = []
    permission_classes: list[Any] = []
    methods = "POST, OPTIONS"


class LoginView(_PublicAuthView):
    throttle_classes = [SignInRateThrottle, AccountRateThrottle]

    def post(self, request: Request) -> Response:
        self.check_origin(request)
        data = request.data if isinstance(request.data, dict) else {}
        return _answer(service.sign_in(data.get("login"), data.get("password")))


class LoginMfaView(_PublicAuthView):
    throttle_classes = [SignInRateThrottle, AccountRateThrottle]

    def post(self, request: Request) -> Response:
        self.check_origin(request)
        data = request.data if isinstance(request.data, dict) else {}
        return _answer(service.sign_in_mfa(data.get("mfa_token"), data.get("code")))


class RefreshView(_PublicAuthView):
    throttle_classes = [RefreshRateThrottle]

    def post(self, request: Request) -> Response:
        self.check_origin(request)
        try:
            return _answer(service.refresh(request.COOKIES.get(REFRESH_COOKIE)))
        except ApiError as exc:
            if exc.status == 401:  # a dead cookie is removed so the console stops retrying
                response = Response(
                    {"code": exc.code, "message": exc.message, "details": exc.details},
                    status=401,
                    exception=True,
                )
                _clear_refresh(response)
                return response
            raise


class LogoutView(_PublicAuthView):
    """Works with the access token, the refresh cookie, or neither (then nothing to close)."""

    authentication_classes = [StaffJWTAuthentication]

    def perform_authentication(self, request: Request) -> None:
        try:
            request.user  # noqa: B018 - resolves the token now
        except ApiError:
            request.user = None  # an expired access token still lets the cookie sign out

    def post(self, request: Request) -> Response:
        self.check_origin(request)
        user = request.user if isinstance(request.user, StaffPrincipal) else None
        everywhere = str(request.query_params.get("everywhere", "")).lower() in {"1", "true"}
        closed = service.sign_out(user, request.COOKIES.get(REFRESH_COOKIE), everywhere)
        response = Response({"signed_out": True, "sessions_closed": closed})
        _clear_refresh(response)
        return response


class MeView(_AuthView):
    def get(self, request: Request) -> Response:
        return Response(request.user.describe())


class PasswordView(_AuthView):
    def post(self, request: Request) -> Response:
        data = request.data if isinstance(request.data, dict) else {}
        return Response(
            service.change_password(
                request.user, data.get("current_password"), data.get("new_password")
            )
        )


class MfaEnrolView(_AuthView):
    def post(self, request: Request) -> Response:
        return Response(service.mfa_enrol(request.user))


class MfaConfirmView(_AuthView):
    def post(self, request: Request) -> Response:
        data = request.data if isinstance(request.data, dict) else {}
        return Response(service.mfa_confirm(request.user, data.get("code")))
