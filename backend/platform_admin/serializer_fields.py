from django.core.exceptions import ImproperlyConfigured
from rest_framework import serializers

from .context import get_current_tenant_id


class TenantPrimaryKeyRelatedField(serializers.PrimaryKeyRelatedField):
    def get_queryset(self):
        queryset = super().get_queryset()
        if queryset is None:
            return queryset
        tenant_id = get_current_tenant_id()
        if not tenant_id:
            raise ImproperlyConfigured(
                f"{queryset.model._meta.label} relation requires a tenant context."
            )
        return queryset.filter(tenant_id=tenant_id)
