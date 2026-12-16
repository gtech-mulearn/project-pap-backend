"""Print the hash to store in `user.email_sha256` for a staff member's sign-in email.

    python manage.py staff_email_hash checker@example.org

The command only computes; it does not touch the database, so the email never reaches it or
its logs. The database manager stores the printed value on the person's account, e.g.

    SET LOCAL pap.user_id = '<admin user id>';
    UPDATE "user" SET email_sha256 = '<printed hash>' WHERE id = '<staff user id>';

A ticked row in the collection sheet is then verified in that person's name when its
"Verified by" holds this email and the person holds the checker role.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from pap.util.emails import email_sha256, is_email


class Command(BaseCommand):
    help = "Print the email_sha256 value for a staff sign-in email (no database access)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("email")

    def handle(self, *args: Any, **options: Any) -> None:
        email: str = options["email"]
        if not is_email(email):
            raise CommandError(f"{email!r} is not an email address")
        self.stdout.write(email_sha256(email))
