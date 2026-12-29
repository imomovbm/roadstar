from django.conf import settings
from django.core.checks import Warning, register


# Name in .env: (name in the settings, what does not work without it)
KEYS = {
    'ESKIZ_EMAIL': ('ESKIZ_EMAIL', "SMS will not be sent"),
    'ESKIZ_PASSWORD': ('ESKIZ_PASSWORD', "SMS will not be sent"),
    'SOLIQ_API_KEY': ('SOLIQ_API_KEY', "company lookup by INN will not work"),
    'SITE_EMAIL_PASSWORD': ('EMAIL_HOST_PASSWORD', "organisations without their own Gmail will not send e-mails"),
}


def missing_keys():
    """{name in .env: what does not work}. The start page of /apendos/ shows them too."""
    return {name: effect for name, (setting, effect) in KEYS.items() if not getattr(settings, setting)}


@register()
def external_services_configured(app_configs, **kwargs):
    """Shown by `manage.py check` and `manage.py migrate` when a key is missing."""
    return [Warning(f"{name} is missing from .env: {effect}.", id='contracts.W001') for name, effect in missing_keys().items()]
