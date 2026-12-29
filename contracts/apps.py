from django.apps import AppConfig
from django.core.signals import request_finished


class ContractsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'contracts'

    def ready(self):
        from . import checks  # noqa: F401  (registers the checks)
        from . import activity
        from .didox_documents import check_statuses
        from .notifications import check_queue
        activity.connect()
        request_finished.connect(check_queue, dispatch_uid='contracts.notifications')
        request_finished.connect(check_statuses, dispatch_uid='contracts.didox')
