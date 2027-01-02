from rest_framework_simplejwt.tokens import RefreshToken
import hashlib

from .models import TenantMembership


def password_fingerprint(user) -> str:
    return hashlib.sha256((user.password or "").encode()).hexdigest()[:24]


def active_memberships(user):
    return TenantMembership.objects.select_related("tenant").filter(
        user=user,
        is_active=True,
        tenant__is_active=True,
    )


def issue_tenant_tokens(user, membership, lifetime_overrides=None):
    refresh = RefreshToken.for_user(user)
    claims = {
        "username": user.username,
        "groups": list(user.groups.values_list("name", flat=True)),
        "tenant_id": str(membership.tenant_id),
        "tenant_slug": membership.tenant.slug,
        "membership_version": membership.token_version,
        "tenant_version": membership.tenant.config_version,
        "pwd": password_fingerprint(user),
    }
    for key, value in claims.items():
        refresh[key] = value
    if lifetime_overrides:
        refresh.set_exp(lifetime=lifetime_overrides["refresh"])
    access = refresh.access_token
    if lifetime_overrides:
        access.set_exp(lifetime=lifetime_overrides["access"])
    for key, value in claims.items():
        access[key] = value
    return {"refresh": str(refresh), "access": str(access)}


def workspace_payload(membership):
    return {
        "id": str(membership.tenant_id),
        "name": membership.tenant.name,
        "slug": membership.tenant.slug,
        "short_code": membership.tenant.short_code,
        "timezone": membership.tenant.timezone,
        "currency": membership.tenant.currency,
        "is_default": membership.is_default,
        "is_tenant_admin": membership.is_tenant_admin,
    }
