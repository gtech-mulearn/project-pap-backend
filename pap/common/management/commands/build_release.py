"""Build an open data release (pap/api/releases/build.py).

    python manage.py build_release 2027-02 --check     # build, count, delete
    python manage.py build_release 2027-02             # publish

Publishing needs PAP_RELEASE_LICENCE (the owner's decision) and PAP_MEDIA_DIR. The files go to
<media>/releases/<version>/ and GET /api/v1/releases lists them at once.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser

from pap.api.releases import helpers
from pap.api.releases.build import ReleaseError, build
from pap.api.releases.constants import LICENCES, VERSION


class Command(BaseCommand):
    help = "Build an open data release: CSV tables, data package, licence and checksums."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("version", help="the month or day, such as 2027-02")
        parser.add_argument("--check", action="store_true", help="build and delete; no licence")
        parser.add_argument("--database", default="importer", help="login that reads the hashes")

    def handle(self, *args: Any, **options: Any) -> None:
        version: str = options["version"]
        if not VERSION.fullmatch(version):
            raise CommandError("version must be a month or a day, such as 2027-02 or 2027-02-01")
        released = helpers.packages()
        previous = released[0] if released else None
        try:
            if options["check"]:
                with tempfile.TemporaryDirectory() as temp:
                    licence = settings.RELEASE_LICENCE or next(iter(LICENCES))
                    package = build(
                        Path(temp) / version, version, licence, previous, options["database"]
                    )
            else:
                package = self._publish(version, previous, options["database"])
        except ReleaseError as exc:
            raise CommandError(str(exc)) from exc
        for resource in package["resources"]:
            self.stdout.write(f"  {resource['path']}: {resource['rows']} rows")
        if options["check"]:
            self.stdout.write(self.style.WARNING("check only: nothing was published"))
        else:
            self.stdout.write(self.style.SUCCESS(f"release {version} is published"))

    def _publish(
        self, version: str, previous: dict[str, Any] | None, database: str
    ) -> dict[str, Any]:
        if not settings.RELEASE_LICENCE:
            raise ReleaseError("set PAP_RELEASE_LICENCE first: the licence is not decided")
        root = helpers.folder()
        if root is None:
            raise ReleaseError("set PAP_MEDIA_DIR first: there is no public folder")
        final = root / version
        if final.exists():
            raise ReleaseError(f"release {version} is there already; a release is never changed")
        # Built beside its place, then renamed: a reader never sees half a release.
        draft = root / f".building-{version}"
        package = build(draft, version, settings.RELEASE_LICENCE, previous, database)
        draft.rename(final)
        return package
