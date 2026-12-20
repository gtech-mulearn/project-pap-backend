"""Staff account admin routes under /staff/v1/users/ (the list is in pap/staff/urls.py)."""

from django.urls import path, re_path

from pap.accounts.admin_views import (
    RoleCatalogueView,
    UserActionView,
    UserHistoryView,
    UserRolesView,
    UserRoleView,
    UserView,
)

urlpatterns = [
    path("roles", RoleCatalogueView.as_view(), name="staff-user-role-catalogue"),
    path("<uuid:pk>", UserView.as_view(), name="staff-user"),
    path("<uuid:pk>/history", UserHistoryView.as_view(), name="staff-user-history"),
    path("<uuid:pk>/roles", UserRolesView.as_view(), name="staff-user-roles"),
    path("<uuid:pk>/roles/<uuid:grant>", UserRoleView.as_view(), name="staff-user-role"),
    re_path(
        r"^(?P<pk>[0-9a-f-]{36})/(?P<action>deactivate|reactivate|password|unlock|mfa/reset)$",
        UserActionView.as_view(),
        name="staff-user-action",
    ),
]
