from django.apps import AppConfig


class CommonConfig(AppConfig):
    name = "pap.common"
    label = "common"
    verbose_name = "Common"

    def ready(self) -> None:
        from pap.common.logging import configure_structlog

        configure_structlog()
