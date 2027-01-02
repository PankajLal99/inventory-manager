from contextlib import contextmanager
from contextvars import ContextVar

from django.core.exceptions import ImproperlyConfigured


_current_tenant_id = ContextVar("current_tenant_id", default=None)
_current_tenant = ContextVar("current_tenant", default=None)


def set_current_tenant(tenant):
    tenant_id = getattr(tenant, "pk", tenant)
    _current_tenant.set(tenant if hasattr(tenant, "_meta") else None)
    return _current_tenant_id.set(str(tenant_id) if tenant_id else None)


def clear_current_tenant():
    _current_tenant_id.set(None)
    _current_tenant.set(None)


def get_current_tenant_id():
    return _current_tenant_id.get()


def get_current_tenant():
    tenant = _current_tenant.get()
    if tenant is None and _current_tenant_id.get():
        from .models import Tenant

        tenant = Tenant.objects.filter(pk=_current_tenant_id.get()).first()
        if tenant is None:
            raise ImproperlyConfigured("Resolved tenant no longer exists.")
        _current_tenant.set(tenant)
    return tenant


def require_current_tenant():
    tenant = get_current_tenant()
    if tenant is None:
        raise ImproperlyConfigured("A tenant context is required for this operation.")
    return tenant


@contextmanager
def tenant_context(tenant):
    token = set_current_tenant(tenant)
    prior = _current_tenant.get()
    try:
        yield tenant
    finally:
        _current_tenant_id.reset(token)
        _current_tenant.set(prior)
