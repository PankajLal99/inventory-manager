import hashlib
import hmac
import re

from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied


_ALLOWED = {
    'product-list-create': {'GET'},
    'product-detail': {'GET'},
    'category-list-create': {'GET'},
    'brand-list-create': {'GET'},
    'store-list-create': {'GET'},
    'warehouse-list-create': {'GET'},
    'supplier-list-create': {'GET'},
    'purchase-list-create': {'GET', 'POST'},
    'purchase-detail': {'GET', 'PATCH'},
    'purchase-items': {'GET', 'POST', 'PATCH', 'DELETE'},
    'expense-list-create': {'GET', 'POST'},
    'expense-type-suggestions': {'GET'},
    'expense-borrower-suggestions': {'GET'},
    'global-search': {'GET'},
    'stock-list': {'GET'},
    'stock-fast-list': {'GET'},
    'stock-fast-detail': {'GET'},
    'stock-low': {'GET'},
    'stock-out-of-stock': {'GET'},
    'invoice-list-create': {'GET'},
    'invoice-detail': {'GET'},
    'repair-invoices-list': {'GET'},
    'repair-status-choices': {'GET'},
    'update-repair-status': {'PATCH'},
    'cart-list-create': {'POST'},
    'cart-detail': {'GET'},
    'cart-items': {'POST'},
    'customer-list-create': {'GET', 'POST'},
    'customer-detail': {'GET', 'PATCH'},
    'customer-balance': {'GET'},
    'supplier-list-create': {'GET', 'POST'},
    'ledger-by-customer': {'GET'},
    'internal-customer-list-create': {'GET'},
    'internal-customer-detail': {'GET'},
    'internal-ledger-entry-list-create': {'GET', 'POST'},
    'internal-ledger-entry-retrieve-update-destroy': {'GET', 'PATCH'},
    'internal-ledger-customer-detail': {'GET'},
    'payment-reminder-list-create': {'GET', 'POST'},
    'credit-customer-search': {'GET'},
    'credit-customer-detail': {'GET'},
    'credit-product-list-create': {'GET'},
    'credit-product-search': {'GET'},
    'credit-invoice-list': {'GET'},
    'credit-invoice-detail': {'GET'},
    'credit-ledger-list': {'GET'},
    'credit-ledger-statement': {'GET'},
    'credit-ledger-collection-update': {'PATCH'},
    'salary-book-employee-list-create': {'GET'},
    'salary-book-employee-attendance': {'GET'},
    'salary-book-employee-advances': {'GET'},
    'salary-book-attendance-list-create': {'GET', 'POST'},
    'salary-book-leave-list-create': {'GET', 'POST'},
    'credit-cart-list-create': {'POST'},
    'credit-cart-detail': {'GET'},
    'credit-cart-items': {'POST'},
    'credit-cart-item-detail': {'PATCH', 'DELETE'},
    'waba-group-list-create': {'GET', 'POST'},
    'waba-group-detail': {'GET', 'PATCH', 'PUT', 'DELETE'},
    'waba-group-check-membership': {'POST'},
    'waba-customer-groups': {'GET', 'POST', 'DELETE'},
    'waba-catalog-links': {'POST'},
    'waba-sync-mt-employees': {'GET', 'POST'},
    'waba-attendance-notify': {'POST'},
    'waba-stock-updates-dispatch': {'GET', 'POST'},
    'waba-payment-reminders': {'GET', 'POST'},
    'waba-payment-reminder-send': {'POST'},
    'waba-credit-invoice-image': {'GET'},
    'waba-credit-invoice-photo': {'GET'},
    'waba-credit-invoice-send': {'POST'},
    'waba-credit-ledger-photo': {'GET'},
    'waba-pos-invoice-photo': {'GET'},
    'waba-pos-invoice-auto-dispatch': {'POST'},
    'waba-payment-send-ledger': {'POST'},
    'waba-config': {'GET'},
    'waba-dispatch-logs': {'GET'},
}


def _positive_integer(value):
    return type(value) is int and value > 0


def _validate_write(request, name):
    if request.method not in {'POST', 'PATCH'}:
        return
    data = request.data
    if not isinstance(data, dict):
        raise PermissionDenied('Invalid service operation.')
    if name == 'credit-cart-list-create':
        valid = (set(data) == {'store', 'credit_customer_id'}
                 and _positive_integer(data['store']) and _positive_integer(data['credit_customer_id']))
    elif name == 'credit-cart-items':
        product_keys = {'catalog_product_id', 'credit_product_id'} & data.keys()
        valid = (len(product_keys) == 1 and set(data) == product_keys | {'quantity', 'unit_price'}
                 and _positive_integer(data[next(iter(product_keys))])
                 and _positive_integer(data['quantity']) and data['unit_price'] == '0.00')
    elif name == 'credit-cart-item-detail':
        valid = set(data) == {'quantity'} and _positive_integer(data['quantity'])
    elif name == 'purchase-list-create':
        valid = data.get('status', 'draft') == 'draft'
    elif name == 'purchase-detail':
        valid = 'status' not in data or data.get('status') == 'draft'
    elif name == 'purchase-items':
        valid = True
    elif name in {
        'internal-ledger-entry-list-create',
        'internal-ledger-entry-retrieve-update-destroy',
        'payment-reminder-list-create',
        'cart-list-create',
        'cart-items',
        'update-repair-status',
        'salary-book-attendance-list-create',
        'salary-book-leave-list-create',
        'customer-list-create',
        'customer-detail',
        'supplier-list-create',
        'credit-ledger-collection-update',
        'expense-list-create',
    }:
        valid = True
    elif name and name.startswith('waba-'):
        valid = True
    else:
        valid = False
    if not valid:
        raise PermissionDenied('Service credential permits quantity-only draft cart operations.')


class MCPServiceAuthentication(BaseAuthentication):
    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != b'mcp':
            return None
        if len(parts) != 2 or not re.fullmatch(rb'[A-Za-z0-9_-]{43,128}', parts[1]):
            raise AuthenticationFailed('Invalid service credential.')

        expected = settings.MCP_SERVICE_KEY_SHA256
        username = settings.MCP_SERVICE_USERNAME
        actual = hashlib.sha256(parts[1]).hexdigest()
        if not username or not re.fullmatch(r'[0-9a-f]{64}', expected) or not hmac.compare_digest(actual, expected):
            raise AuthenticationFailed('Invalid service credential.')

        user = get_user_model().objects.filter(username=username, is_active=True).first()
        if user is None or user.has_usable_password():
            raise AuthenticationFailed('Service account is unavailable.')
        if settings.MCP_SERVICE_ADMIN_ACCESS:
            if not user.is_staff or not user.is_superuser:
                raise AuthenticationFailed('Service account is not an administrator.')
            return user, 'mcp-service'
        if user.is_staff or user.is_superuser:
            raise AuthenticationFailed('Service account is unavailable.')

        from backend.platform_admin.context import set_current_tenant
        from backend.platform_admin.models import TenantMembership

        membership = TenantMembership.objects.select_related('tenant').filter(
            user=user,
            tenant__slug=settings.MCP_SERVICE_TENANT_SLUG,
            is_active=True,
            tenant__is_active=True,
        ).first()
        if membership is None and settings.TENANT_BIND_LEGACY_SINGLE:
            from backend.platform_admin.models import Tenant

            tenant = Tenant.objects.filter(
                slug=settings.MCP_SERVICE_TENANT_SLUG,
                is_active=True,
            ).first()
            if tenant:
                membership, _ = TenantMembership.objects.get_or_create(
                    user=user,
                    tenant=tenant,
                    defaults={'is_default': True},
                )
        if membership is None:
            raise AuthenticationFailed('Service credential has no active tenant binding.')
        set_current_tenant(membership.tenant)
        request.tenant = membership.tenant
        request.membership = membership

        match = request.resolver_match
        name = match.url_name if match else None
        if request.method not in _ALLOWED.get(name, set()):
            raise PermissionDenied('Service credential is not authorized for this operation.')
        if name == 'global-search' and request.query_params.get('type', '').strip().lower() != 'product':
            raise PermissionDenied('Service credential only permits product global search.')
        _validate_write(request, name)
        if name in {'credit-cart-detail', 'credit-cart-items', 'credit-cart-item-detail'}:
            from backend.credit.models import CreditCart
            if not CreditCart.objects.filter(pk=match.kwargs['pk'], created_by=user).exists():
                raise PermissionDenied('Service credential is not authorized for this cart.')
        return user, 'mcp-service'
