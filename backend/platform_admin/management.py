from django.conf import settings
from django.core.management.base import CommandError

from .context import tenant_context
from .models import PlatformAudit, Tenant


class TenantCommandMixin:
    def add_arguments(self, parser):
        parser.add_argument(
            "--tenant",
            default="",
            help="Tenant slug. Required outside the legacy single-tenant test bridge.",
        )
        return super().add_arguments(parser)

    def execute(self, *args, **options):
        slug = str(options.get("tenant") or "").strip()
        if not slug:
            if not getattr(settings, "TENANT_BIND_LEGACY_SINGLE", False):
                raise CommandError("--tenant=<slug> is required for this command.")
            tenant = Tenant.objects.filter(
                slug="manish-traders",
                is_active=True,
            ).first()
        else:
            tenant = Tenant.objects.filter(slug=slug, is_active=True).first()
        if tenant is None:
            raise CommandError("The requested tenant is not active or does not exist.")

        PlatformAudit.objects.create(
            tenant=tenant,
            action="management_command_started",
            target_type="management_command",
            target_id=self.__module__.rsplit(".", 1)[-1],
        )
        with tenant_context(tenant):
            return super().execute(*args, **options)
