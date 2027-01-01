from django.apps import AppConfig
from django.conf import settings
from django.core.checks import Error, Tags, Warning, register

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


@register()
def check_middleware_listed_once(app_configs, **kwargs):
    middleware = getattr(settings, 'MIDDLEWARE', None) or []
    middleware_paths = {
        'silk.middleware.SilkyMiddleware',
        SilkyConfig().SILKY_MIDDLEWARE_CLASS,
    }
    count = sum(1 for entry in middleware if entry in middleware_paths)
    if count > 1:
        return [Error(
            f"SilkyMiddleware is listed {count} times in MIDDLEWARE.",
            hint=(
                "Remove the duplicate entries. Each SilkyMiddleware instance intercepts "
                "the request, so the duplicate tries to record the response twice and "
                "raises an IntegrityError."
            ),
            id="silk.E001",
        )]
    return []
