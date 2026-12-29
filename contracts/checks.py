from django.conf import settings
from django.core.checks import Warning, register


# What does not work without a key. The start page of /apendos/ shows them too.
EFFECTS = {
    'ESKIZ_EMAIL': "SMS will not be sent",
    'ESKIZ_PASSWORD': "SMS will not be sent",
    'SOLIQ_API_KEY': "company lookup by INN will not work",
}


@register()
def external_services_configured(app_configs, **kwargs):
    """Shown by `manage.py check` and `manage.py migrate` when a key is missing."""
    return [
        Warning(f"{name} is missing from .env: {effect}.", id='contracts.W001')
        for name, effect in EFFECTS.items() if not getattr(settings, name)
    ]
