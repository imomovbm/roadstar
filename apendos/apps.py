from django.apps import AppConfig


class ApendosConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apendos'

    def ready(self):
        from . import recording
        recording.connect()
