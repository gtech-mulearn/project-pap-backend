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

Roles: admin (national or one state), editor, checker, extractor (one state each).
"""

from __future__ import annotations

from typing import Any

from rest_framework.request import Request
from rest_framework.response import Response

from pap.accounts import users
from pap.accounts.views import _AuthView


class _AdminView(_AuthView):
    methods = "GET, POST, PATCH, DELETE, OPTIONS"
    allow_pending = False
    any_role = False
    read_roles: tuple[str, ...] = ()  # admin only
    write_roles: tuple[str, ...] = ()


class UsersView(_AdminView):
    def get(self, request: Request) -> Response:
        return Response(users.list_users())

    def post(self, request: Request) -> Response:
        return Response(users.create_user(request.user, request.data), status=201)


class UserView(_AdminView):
    def get(self, request: Request, pk: Any) -> Response:
        return Response(users.get_user(pk))

    def patch(self, request: Request, pk: Any) -> Response:
        return Response(users.update_user(request.user, pk, request.data))


class UserActionView(_AdminView):
    """POST users/{id}/deactivate | reactivate | password | unlock | mfa/reset"""

    def post(self, request: Request, pk: Any, action: str) -> Response:
        actor = request.user
        if action == "deactivate":
            return Response(users.set_active(actor, pk, False, request.data))
        if action == "reactivate":
            return Response(users.set_active(actor, pk, True, request.data))
        if action == "password":
            return Response(users.reset_password(actor, pk, request.data))
        if action == "unlock":
            return Response(users.unlock(actor, pk))
        if action == "mfa/reset":
            return Response(users.reset_mfa(actor, pk))
        from pap.util.response import not_found

        raise not_found("account action")


class UserRolesView(_AdminView):
    def post(self, request: Request, pk: Any) -> Response:
        return Response(users.grant_role(request.user, pk, request.data), status=201)


class UserRoleView(_AdminView):
    def delete(self, request: Request, pk: Any, grant: Any) -> Response:
        return Response(users.revoke_role(request.user, pk, grant, request.data))
