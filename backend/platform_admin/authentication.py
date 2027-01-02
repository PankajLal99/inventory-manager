from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken
from django.conf import settings

from .context import set_current_tenant
from .models import TenantMembership
from .tokens import password_fingerprint


class TenantJWTAuthentication(JWTAuthentication):
    legacy_bridge_enabled = True

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        token_pwd = validated_token.get("pwd")
        if token_pwd and token_pwd != password_fingerprint(user):
            raise InvalidToken("Password changed. Please log in again.")
        tenant_id = validated_token.get("tenant_id")
        memberships = (
            TenantMembership.objects.select_related("tenant")
            .filter(user=user, is_active=True, tenant__is_active=True)
        )

        if not tenant_id:
            if not memberships.exists():
                if validated_token.get("platform") and user.is_superuser:
                    user.current_platform = True
                    return user
                if not getattr(settings, 'TENANT_BIND_LEGACY_SINGLE', False):
                    raise InvalidToken('Workspace membership is required.')
                return user
            if not self.legacy_bridge_enabled:
                raise InvalidToken("Workspace selection is required.")
            memberships = memberships.filter(tenant__slug="manish-traders")
            if memberships.count() != 1 or TenantMembership.objects.filter(
                user=user,
                is_active=True,
                tenant__is_active=True,
            ).count() != 1:
                raise InvalidToken("Workspace selection is required.")
            membership = memberships.first()
            tenant = membership.tenant
        else:
            membership = memberships.filter(
                tenant_id=tenant_id,
            ).first()
            if membership is None:
                raise InvalidToken("Workspace membership is inactive.")
            tenant = membership.tenant
            if validated_token.get("membership_version") != membership.token_version:
                raise InvalidToken("Workspace session was revoked.")
            if validated_token.get("tenant_version") != tenant.config_version:
                raise InvalidToken("Workspace configuration changed.")

        membership.touch()
        set_current_tenant(tenant)
        user.current_tenant = tenant
        user.current_membership = membership
        return user

    def authenticate(self, request):
        result = super().authenticate(request)
        if result:
            user, token = result
            request.tenant = getattr(user, "current_tenant", None)
            request.membership = getattr(user, "current_membership", None)
            return user, token
        return result
