from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "pap.accounts"
    label = "pap_accounts"  # "auth" is Django's own label
    default_auto_field = "django.db.models.BigAutoField"
