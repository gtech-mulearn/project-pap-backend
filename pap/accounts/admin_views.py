"""Staff account admin (/staff/v1/users). Admins only.

    GET    users                              every staff account (no email: only `email_set`)
    POST   users                              {username, display_name, email, password,
                                               roles: [{role, state, reason}]}
    GET    users/{id}
    PATCH  users/{id}                         {display_name, email}
    POST   users/{id}/deactivate              {reason}   closes every session at once
    POST   users/{id}/reactivate              {reason}
    POST   users/{id}/password                {password} temporary; changed at next sign-in
    POST   users/{id}/unlock
    POST   users/{id}/mfa/reset               lost phone: 2FA is set up again at next sign-in
    POST   users/{id}/roles                   {role, state, reason}
    DELETE users/{id}/roles/{grant id}        {reason}
    GET    users/roles                        the roles to grant and the states (by name)
    GET    users/{id}/history                 what happened to the account, newest first

Every write takes ?check=1 to preview: it runs fully and is undone.

Roles: admin (national or one state), editor, checker, extractor (one state each).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.db import transaction
from rest_framework.request import Request
from rest_framework.response import Response

from pap.accounts import db, users
from pap.accounts.views import _AuthView


class _AdminView(_AuthView):
    methods = "GET, POST, PATCH, DELETE, OPTIONS"
    allow_pending = False
    any_role = False
    read_roles: tuple[str, ...] = ()  # admin only
    write_roles: tuple[str, ...] = ()

    def write(self, request: Request, work: Callable[[], Any], status: int = 200) -> Response:
        """Run an account change; with ?check=1 run it fully and undo it (the console's
        Preview step, note N17): every guard (last admin, yourself) answers as it would."""
        check = str(request.query_params.get("check", "")).lower() in {"1", "true", "yes"}
        if not check:
            return Response(work(), status=status)
        with transaction.atomic(using=db.alias()):
            result = work()
            transaction.set_rollback(True, using=db.alias())
        if isinstance(result, dict):
            result = {**result, "check": True, "saved": False}
        return Response(result, status=200)


class UsersView(_AdminView):
    def get(self, request: Request) -> Response:
        return Response(users.list_users(request.query_params))

    def post(self, request: Request) -> Response:
        return self.write(request, lambda: users.create_user(request.user, request.data), 201)


class RoleCatalogueView(_AdminView):
    """GET users/roles: the roles an admin can grant, and the states (A27)."""

    def get(self, request: Request) -> Response:
        return Response(users.role_catalogue())


class UserHistoryView(_AdminView):
    """GET users/{id}/history: what happened to an account and who did it (A27)."""

    def get(self, request: Request, pk: Any) -> Response:
        return Response(users.account_history(pk, request.query_params))


class UserView(_AdminView):
    def get(self, request: Request, pk: Any) -> Response:
        return Response(users.get_user(pk))

    def patch(self, request: Request, pk: Any) -> Response:
        return self.write(request, lambda: users.update_user(request.user, pk, request.data))


class UserActionView(_AdminView):
    """POST users/{id}/deactivate | reactivate | password | unlock | mfa/reset"""

    def post(self, request: Request, pk: Any, action: str) -> Response:
        actor = request.user
        actions: dict[str, Callable[[], Any]] = {
            "deactivate": lambda: users.set_active(actor, pk, False, request.data),
            "reactivate": lambda: users.set_active(actor, pk, True, request.data),
            "password": lambda: users.reset_password(actor, pk, request.data),
            "unlock": lambda: users.unlock(actor, pk),
            "mfa/reset": lambda: users.reset_mfa(actor, pk),
        }
        if action not in actions:
            from pap.util.response import not_found

            raise not_found("account action")
        return self.write(request, actions[action])


class UserRolesView(_AdminView):
    def post(self, request: Request, pk: Any) -> Response:
        return self.write(request, lambda: users.grant_role(request.user, pk, request.data), 201)


class UserRoleView(_AdminView):
    def delete(self, request: Request, pk: Any, grant: Any) -> Response:
        return self.write(request, lambda: users.revoke_role(request.user, pk, grant, request.data))
