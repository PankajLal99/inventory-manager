from django.apps import AppConfig


class WabaConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'backend.waba'
    verbose_name = 'WhatsApp Business Groups & IntraFlow Automation'

    def ready(self):
        from . import signals  # noqa: F401
