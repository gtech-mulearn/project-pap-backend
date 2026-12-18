"""Create an admin account: how the database manager makes the first one.

    python manage.py create_admin --username asha.admin --display-name "Asha" --email a@x.org

The password is asked for twice (never on the command line, so it stays out of the shell
history and process list). For a script, pipe it in with --password-stdin. The account is
recorded as made by the `system` service account, holds the national admin role and must
choose a new password, and set up two-step sign-in, at its first sign-in. Every later
account is made by an admin through POST /staff/v1/users.

The email is stored only as a one-way hash. Refused when the username or email is taken.
"""

from __future__ import annotations

import getpass
import sys
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import connections, transaction

from pap.accounts import users
from pap.util.response import ApiError


class Command(BaseCommand):
    help = "Create an admin staff account (the first one, or a replacement)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--username", required=True)
        parser.add_argument("--display-name", required=True)
        parser.add_argument("--email", required=True)
        parser.add_argument(
            "--password-stdin", action="store_true", help="read the password from stdin"
        )
        parser.add_argument(
            "--database",
            default=None,
            help="database alias (default: PAP_AUTH_DATABASE, the staff write login)",
        )

    def _password(self, from_stdin: bool) -> str:
        if from_stdin:
            return sys.stdin.readline().rstrip("\r\n")
        first = getpass.getpass("Password: ")
        if first != getpass.getpass("Password again: "):
            raise CommandError("The two passwords differ.")
        return first

    def handle(self, *args: Any, **options: Any) -> None:
        alias = options["database"] or settings.AUTH_DATABASE
        if alias not in settings.DATABASES:
            raise CommandError(f"No database alias {alias!r}: set the staff write login.")
        password = self._password(options["password_stdin"])
        try:
            with transaction.atomic(using=alias), connections[alias].cursor() as cur:
                user_id = users.create_first_admin(
                    cur, options["username"], options["display_name"], options["email"], password
                )
        except ApiError as exc:
            details = f" {exc.details}" if exc.details else ""
            raise CommandError(f"{exc.message}{details}") from exc
        self.stdout.write(
            f"Admin {options['username'].strip().lower()} created ({user_id}). "
            "Sign in at /staff/v1/auth/login; a new password and two-step sign-in are "
            "asked for at the first sign-in."
        )
