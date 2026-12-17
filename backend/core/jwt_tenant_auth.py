"""JWT auth that sets request.retailer after the user is resolved (DRF runs after TenantMiddleware)."""

from django.utils.translation import gettext_lazy as _
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed, InvalidToken
from rest_framework_simplejwt.settings import api_settings

from backend.tenants.tenancy import resolve_request_retailer


class JWTAuthenticationWithTenant(JWTAuthentication):
    def get_user(self, validated_token):
        """Fetch user with retailer, default_store, and groups preloaded to avoid per-request N+1 queries."""
        try:
            user_id = validated_token[api_settings.USER_ID_CLAIM]
        except KeyError:
            raise InvalidToken(_('Token contained no recognizable user identification'))

        try:
            user = (
                self.user_model.objects.select_related('retailer', 'default_store')
                .prefetch_related('groups')
                .get(**{api_settings.USER_ID_FIELD: user_id})
            )
        except self.user_model.DoesNotExist:
            raise AuthenticationFailed(_('User not found'), code='user_not_found')

        if api_settings.CHECK_USER_IS_ACTIVE and not user.is_active:
            raise AuthenticationFailed(_('User is inactive'), code='user_inactive')

        return user

    def authenticate(self, request):
        result = super().authenticate(request)
        if result is not None:
            user, validated_token = result
            request.user = user
            request.retailer = resolve_request_retailer(request)
        return result
