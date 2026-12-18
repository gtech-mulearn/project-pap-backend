"""Sign-in routes, mounted at /staff/v1/auth/ (pap/staff/urls.py)."""

from django.urls import path

from pap.accounts.views import (
    LoginMfaView,
    LoginView,
    LogoutView,
    MeView,
    MfaConfirmView,
    MfaEnrolView,
    PasswordView,
    RefreshView,
)

urlpatterns = [
    path("login", LoginView.as_view(), name="auth-login"),
    path("login/mfa", LoginMfaView.as_view(), name="auth-login-mfa"),
    path("refresh", RefreshView.as_view(), name="auth-refresh"),
    path("logout", LogoutView.as_view(), name="auth-logout"),
    path("me", MeView.as_view(), name="auth-me"),
    path("me/password", PasswordView.as_view(), name="auth-me-password"),
    path("me/mfa/enrol", MfaEnrolView.as_view(), name="auth-me-mfa-enrol"),
    path("me/mfa/confirm", MfaConfirmView.as_view(), name="auth-me-mfa-confirm"),
]
