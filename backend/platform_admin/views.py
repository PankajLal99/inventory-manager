from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from .models import (
    PlatformAudit,
    Tenant,
    TenantInvitation,
    TenantMembership,
    TenantRole,
)
from .serializers import (
    PlatformAuditSerializer,
    TenantMembershipSerializer,
    TenantRoleSerializer,
    TenantSerializer,
)
from .tokens import issue_tenant_tokens, workspace_payload
from .permissions import resolve_permission_codename


User = get_user_model()


class IsPlatformAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_active
            and request.user.is_superuser
        )


class TenantViewSet(viewsets.ModelViewSet):
    serializer_class = TenantSerializer
    permission_classes = [permissions.IsAuthenticated, IsPlatformAdmin]
    queryset = Tenant.objects.all()
    lookup_field = "pk"

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        tenant = self.get_object()
        tenant.is_active = True
        tenant.activated_at = timezone.now()
        tenant.deboarded_at = None
        tenant.config_version += 1
        tenant.save(
            update_fields=[
                "is_active",
                "activated_at",
                "deboarded_at",
                "config_version",
                "updated_at",
            ]
        )
        PlatformAudit.objects.create(
            actor=request.user,
            tenant=tenant,
            action="tenant_activated",
            target_type="tenant",
            target_id=str(tenant.id),
        )
        return Response(TenantSerializer(tenant).data)

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def deboard(self, request, pk=None):
        tenant = self.get_object()
        TenantMembership.objects.filter(tenant=tenant, is_active=True).update(
            is_active=False,
        )
        tenant.is_active = False
        tenant.deboarded_at = timezone.now()
        tenant.config_version += 1
        tenant.save(
            update_fields=[
                "is_active",
                "deboarded_at",
                "config_version",
                "updated_at",
            ]
        )
        PlatformAudit.objects.create(
            actor=request.user,
            tenant=tenant,
            action="tenant_deboarded",
            target_type="tenant",
            target_id=str(tenant.id),
        )
        return Response(TenantSerializer(tenant).data)

    @action(detail=True, methods=["post"])
    def invitations(self, request, pk=None):
        tenant = self.get_object()
        email = str(request.data.get("email") or "").strip().lower()
        if not email or "@" not in email:
            return Response(
                {"email": "A valid email is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        invitation, token = TenantInvitation.issue(
            tenant=tenant,
            email=email,
            role_name=str(request.data.get("role_name") or "").strip(),
            is_tenant_admin=bool(request.data.get("is_tenant_admin")),
            created_by=request.user,
        )
        PlatformAudit.objects.create(
            actor=request.user,
            tenant=tenant,
            action="tenant_invitation_created",
            target_type="tenant_invitation",
            target_id=str(invitation.id),
            metadata={"email": invitation.email},
        )
        return Response(
            {
                "id": str(invitation.id),
                "email": invitation.email,
                "tenant_id": str(tenant.id),
                "expires_at": invitation.expires_at,
                "token": token,
                "accept_path": "/accept-invitation",
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get", "post"])
    def memberships(self, request, pk=None):
        tenant = self.get_object()
        if request.method == "GET":
            return Response(
                TenantMembershipSerializer(
                    tenant.memberships.select_related("user").prefetch_related("roles"),
                    many=True,
                ).data
            )
        user_id = request.data.get("user_id")
        username = str(request.data.get("username") or "").strip()
        user = User.objects.filter(pk=user_id).first() if user_id else None
        if user is None and username:
            user = User.objects.filter(username=username).first()
        if user is None:
            return Response(
                {"detail": "An existing user_id or username is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        membership, created = TenantMembership.objects.get_or_create(
            tenant=tenant,
            user=user,
            defaults={
                "is_tenant_admin": bool(request.data.get("is_tenant_admin")),
                "is_default": bool(request.data.get("is_default")),
            },
        )
        if not created:
            membership.is_active = True
            membership.is_tenant_admin = bool(
                request.data.get("is_tenant_admin", membership.is_tenant_admin)
            )
            membership.token_version += 1
            membership.tenant.config_version += 1
            membership.tenant.save(update_fields=["config_version", "updated_at"])
            membership.save(
                update_fields=["is_active", "is_tenant_admin", "token_version"]
            )
        role_names = request.data.get("roles") or []
        if role_names:
            roles = [
                TenantRole.objects.get_or_create(
                    tenant=tenant,
                    name=str(role_name).strip(),
                )[0]
                for role_name in role_names
                if str(role_name).strip()
            ]
            membership.roles.set(roles)
        for field_name, relation in (
            ("granted_permissions", membership.granted_permissions),
            ("denied_permissions", membership.denied_permissions),
        ):
            permission_values = request.data.get(field_name)
            if permission_values is not None:
                resolved = [
                    permission
                    for value in permission_values
                    if (permission := resolve_permission_codename(value)) is not None
                ]
                if len(resolved) != len(permission_values):
                    return Response(
                        {field_name: "Every permission must use app_label.codename."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                relation.set(resolved)
        PlatformAudit.objects.create(
            actor=request.user,
            tenant=tenant,
            action="membership_attached",
            target_type="tenant_membership",
            target_id=str(membership.id),
            metadata={"user_id": user.id},
        )
        return Response(
            TenantMembershipSerializer(membership).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )

    @action(detail=True, methods=["get", "post"])
    def roles(self, request, pk=None):
        tenant = self.get_object()
        if request.method == "GET":
            return Response(TenantRoleSerializer(tenant.roles.all(), many=True).data)
        serializer = TenantRoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        role, _ = TenantRole.objects.get_or_create(
            tenant=tenant,
            name=serializer.validated_data["name"],
            defaults={
                "description": serializer.validated_data.get("description", ""),
            },
        )
        permission_values = request.data.get("permissions") or []
        permissions = [
            permission
            for value in permission_values
            if (permission := resolve_permission_codename(value)) is not None
        ]
        if len(permissions) != len(permission_values):
            return Response(
                {"permissions": "Every permission must use app_label.codename."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if permission_values:
            role.permissions.set(permissions)
        return Response(
            TenantRoleSerializer(role).data,
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=True,
        methods=["patch"],
        url_path=r"memberships/(?P<membership_id>[^/.]+)",
    )
    def membership_detail(self, request, pk=None, membership_id=None):
        tenant = self.get_object()
        membership = get_object_or_404(
            TenantMembership.objects.select_related("user"),
            pk=membership_id,
            tenant=tenant,
        )
        serializer = TenantMembershipSerializer(
            membership,
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        if "is_active" in request.data:
            membership.token_version += 1
            tenant.config_version += 1
            tenant.save(update_fields=["config_version", "updated_at"])
            membership.save(update_fields=["token_version"])
        PlatformAudit.objects.create(
            actor=request.user,
            tenant=tenant,
            action="membership_updated",
            target_type="tenant_membership",
            target_id=str(membership.id),
            metadata=dict(request.data),
        )
        return Response(TenantMembershipSerializer(membership).data)

    @action(detail=True, methods=["get"])
    def audit(self, request, pk=None):
        tenant = self.get_object()
        return Response(
            PlatformAuditSerializer(
                PlatformAudit.objects.filter(tenant=tenant).select_related(
                    "actor",
                    "tenant",
                ),
                many=True,
            ).data
        )


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def switch_workspace(request, tenant_id):
    membership = get_object_or_404(
        TenantMembership.objects.select_related("tenant"),
        tenant_id=tenant_id,
        user=request.user,
        is_active=True,
        tenant__is_active=True,
    )
    TenantMembership.objects.filter(
        user=request.user,
        is_active=True,
        is_default=True,
    ).exclude(pk=membership.pk).update(is_default=False)
    if not membership.is_default:
        membership.is_default = True
        membership.save(update_fields=["is_default"])
    membership.touch()
    return Response(
        {
            "workspace": workspace_payload(membership),
            **issue_tenant_tokens(request.user, membership),
        }
    )


@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@transaction.atomic
def accept_invitation(request):
    token = str(request.data.get("token") or "").strip()
    email = str(request.data.get("email") or "").strip().lower()
    username = str(request.data.get("username") or "").strip()
    password = str(request.data.get("password") or "")
    if not token or not email or not username or not password:
        return Response(
            {"detail": "Token, email, username and password are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    invitation = get_object_or_404(
        TenantInvitation.objects.select_for_update().select_related("tenant"),
        token_sha256=TenantInvitation.digest(token),
    )
    if (
        invitation.accepted_at is not None
        or invitation.expires_at <= timezone.now()
        or invitation.email != email
    ):
        return Response(
            {"detail": "Invitation is invalid or expired."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if User.objects.filter(username=username).exists():
        return Response(
            {"username": "This username is already in use."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        validate_password(password)
    except ValidationError as exc:
        return Response({"password": exc.messages}, status=status.HTTP_400_BAD_REQUEST)

    user = User.objects.create_user(
        username=username,
        email=email,
        password=password,
    )
    membership = TenantMembership.objects.create(
        tenant=invitation.tenant,
        user=user,
        is_tenant_admin=invitation.is_tenant_admin,
        is_default=True,
    )
    if invitation.role_name:
        role, _ = TenantRole.objects.get_or_create(
            tenant=invitation.tenant,
            name=invitation.role_name,
        )
        membership.roles.add(role)
    invitation.accepted_at = timezone.now()
    invitation.accepted_by = user
    invitation.save(update_fields=["accepted_at", "accepted_by"])
    PlatformAudit.objects.create(
        actor=user,
        tenant=invitation.tenant,
        action="tenant_invitation_accepted",
        target_type="tenant_invitation",
        target_id=str(invitation.id),
    )
    if not invitation.tenant.is_active:
        return Response(
            {
                "workspace": workspace_payload(membership),
                "pending_activation": True,
                "detail": "Invitation accepted. A platform operator must activate the workspace.",
            },
            status=status.HTTP_201_CREATED,
        )
    return Response(
        {
            "workspace": workspace_payload(membership),
            **issue_tenant_tokens(user, membership),
        },
        status=status.HTTP_201_CREATED,
    )
