from django.conf import settings
from django.core.checks import Warning, register


@register()
def external_services_configured(app_configs, **kwargs):
    """Shown by `manage.py check` and `manage.py migrate` when a key is missing."""
    effects = {
        'ESKIZ_EMAIL': "SMS will not be sent",
        'ESKIZ_PASSWORD': "SMS will not be sent",
        'SOLIQ_API_KEY': "company lookup by INN will not work",
    }
    didox = ['DIDOX_PARTNER_TOKEN', 'DIDOX_LOGIN', 'DIDOX_PASSWORD']
    if any(getattr(settings, name) for name in didox):  # optional, but only as a whole
        effects.update(dict.fromkeys(didox, "bank details will not be filled in from Didox"))
    return [
        Warning(f"{name} is missing from .env: {effect}.", id='contracts.W001')
        for name, effect in effects.items() if not getattr(settings, name)
    ]
