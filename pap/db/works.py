from __future__ import annotations

from django.db import models

from .base import CurrentProjection, Identity, entity_key, ref


class WorkCurrent(CurrentProjection):
    entity = entity_key("work_current")
    title = models.JSONField(null=True)
    category_code = models.TextField(null=True)
    scheme = ref()
    implementing_org = ref()
    implementing_office_name = models.JSONField(null=True)
    proposed_by_person = ref()
    due_on = models.DateField(null=True)
    is_multi_seat = models.BooleanField(null=True)
    project_reference = models.TextField(null=True)
    sanction_financial_year_start = models.SmallIntegerField(null=True)

    class Meta(CurrentProjection.Meta):
        db_table = "work_current"


class WorkPlace(Identity):
    """A place a work is located in."""

    work = ref(null=False)
    place = ref(null=False)

    class Meta(Identity.Meta):
        db_table = "work_place"


class MoneyEvent(Identity):
    """An official order, payment or certificate of a work (its values are claims)."""

    work = ref(null=False)
    event_key = models.TextField()

    class Meta(Identity.Meta):
        db_table = "money_event"


class FundSchemeCurrent(CurrentProjection):
    entity = entity_key("fund_scheme_current")
    name = models.JSONField(null=True)
    fund_group_code = models.TextField(null=True)

    class Meta(CurrentProjection.Meta):
        db_table = "fund_scheme_current"


class FundPositionCurrent(CurrentProjection):
    entity = entity_key("fund_position_current")
    scheme = ref()
    recipient = ref()
    financial_year_start = models.SmallIntegerField(null=True)
    statement_as_of = models.DateField(null=True)
    allocated_paise = models.BigIntegerField(null=True)
    sanctioned_paise = models.BigIntegerField(null=True)
    released_paise = models.BigIntegerField(null=True)
    spent_paise = models.BigIntegerField(null=True)

    class Meta(CurrentProjection.Meta):
        db_table = "fund_position_current"


class LoanCurrent(CurrentProjection):
    entity = entity_key("loan_current")
    borrower_local_body = ref()
    lender_name = models.JSONField(null=True)
    agreement_reference = models.TextField(null=True)
    purpose = models.JSONField(null=True)
    outstanding_paise = models.BigIntegerField(null=True)
    balance_as_of = models.DateField(null=True)
    interest_rate_pct = models.DecimalField(max_digits=10, decimal_places=5, null=True)
    borrowed_paise = models.BigIntegerField(null=True)
    last_repayment_year = models.SmallIntegerField(null=True)

    class Meta(CurrentProjection.Meta):
        db_table = "loan_current"
