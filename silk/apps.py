from django.apps import AppConfig
from django.core.checks import Tags, Warning, register

from silk.config import SilkyConfig


class SilkAppConfig(AppConfig):
    default_auto_field = "django.db.models.AutoField"
    name = "silk"


@register(Tags.security, deploy=True)
def check_ui_access(app_configs, **kwargs):
    if SilkyConfig().SILKY_AUTHENTICATION or SilkyConfig().SILKY_AUTHORISATION:
        return []
    return [Warning(
        "Anybody can access the Silk user interface, including the requests and SQL queries it records.",
        hint=(
            "Set SILKY_AUTHENTICATION and SILKY_AUTHORISATION to True, or add silk.W001 to "
            "SILENCED_SYSTEM_CHECKS if access is restricted another way."
        ),
        id="silk.W001",
    )]
