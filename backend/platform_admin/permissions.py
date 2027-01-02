from django.contrib.auth.models import Permission
from rest_framework.permissions import BasePermission


def resolve_permission_codename(value):
    app_label, separator, codename = str(value).partition(".")
    if not separator or not app_label or not codename:
        return None
    return Permission.objects.filter(
        content_type__app_label=app_label,
        codename=codename,
    ).first()


class HasTenantPermission(BasePermission):
    def __init__(self, codename):
        self.codename = codename

    def has_permission(self, request, view):
        membership = getattr(request, "membership", None)
        if membership is None or not membership.is_active:
            return False
        permission = resolve_permission_codename(self.codename)
        return permission is not None and membership.has_permission(permission)
