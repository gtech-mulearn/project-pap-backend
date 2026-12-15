"""Candidate declarations (ECI Form 26 affidavits) and their lines.

An affidavit has a `*_current` row with its header values. Its lines (education, assets,
liabilities, criminal cases) are identity rows only: every value of a line is a claim on
the line, read with `published_facts()`.
"""

from __future__ import annotations

from django.db import models

from .base import CurrentProjection, Identity, entity_key, ref


class Affidavit(Identity):
    candidacy = ref(null=False)
    filing_key = models.TextField()

    class Meta(Identity.Meta):
        db_table = "affidavit"


class AffidavitCurrent(CurrentProjection):
    entity = entity_key("affidavit_current")
    candidacy = ref()
    filed_on = models.DateField(null=True)
    source_record = ref()
    age_at_filing = models.SmallIntegerField(null=True)
    occupation = models.JSONField(null=True)
    name_in_affidavit = models.TextField(null=True)
    father_name = models.JSONField(null=True)
    mother_name = models.JSONField(null=True)
    declared_case_count = models.IntegerField(null=True)
    declared_conviction_count = models.IntegerField(null=True)

    class Meta(CurrentProjection.Meta):
        db_table = "affidavit_current"


class AffidavitLine(Identity):
    """One line of an affidavit; its values are claims on the line."""

    affidavit = ref(null=False)
    line_key = models.TextField()

    class Meta(Identity.Meta):
        abstract = True


class AffidavitEducation(AffidavitLine):
    class Meta(AffidavitLine.Meta):
        db_table = "affidavit_education"


class AffidavitAsset(AffidavitLine):
    class Meta(AffidavitLine.Meta):
        db_table = "affidavit_asset"


class AffidavitLiability(AffidavitLine):
    class Meta(AffidavitLine.Meta):
        db_table = "affidavit_liability"


class AffidavitCase(AffidavitLine):
    class Meta(AffidavitLine.Meta):
        db_table = "affidavit_case"
