from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import TenantViewSet, accept_invitation, switch_workspace


router = DefaultRouter()
router.register("platform/tenants", TenantViewSet, basename="platform-tenants")

urlpatterns = [
    path("", include(router.urls)),
    path(
        "workspaces/<uuid:tenant_id>/switch/",
        switch_workspace,
        name="workspace-switch",
    ),
    path(
        "auth/accept-invitation/",
        accept_invitation,
        name="tenant-invitation-accept",
    ),
]
