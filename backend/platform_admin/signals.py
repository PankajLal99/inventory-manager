from django.db.models.signals import m2m_changed
from django.dispatch import receiver

from .models import TenantMembership


@receiver(m2m_changed, sender=TenantMembership.roles.through)
def validate_membership_role_tenant(sender, instance, action, reverse, pk_set, **kwargs):
    if action != "pre_add" or not pk_set:
        return
    from .models import TenantRole

    if reverse:
        role = instance
        invalid = TenantMembership.objects.filter(
            pk__in=pk_set,
        ).exclude(tenant_id=role.tenant_id).exists()
    else:
        invalid = TenantRole.objects.filter(pk__in=pk_set).exclude(
            tenant_id=instance.tenant_id,
        ).exists()
    if invalid:
        raise ValueError("A membership can only receive roles from its tenant.")
