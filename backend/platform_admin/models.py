import uuid
import hashlib
import secrets

from django.conf import settings
from django.contrib.auth.models import Permission
from django.db import models
from django.utils import timezone


class Tenant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=80, unique=True)
    short_code = models.CharField(max_length=16, unique=True, blank=True)
    legal_name = models.CharField(max_length=200, blank=True)
    primary_contact_name = models.CharField(max_length=150, blank=True)
    primary_contact_email = models.EmailField(blank=True)
    currency = models.CharField(max_length=3, default="INR")
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")
    is_active = models.BooleanField(default=True)
    onboarding_started_at = models.DateTimeField(null=True, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    deboarded_at = models.DateTimeField(null=True, blank=True)
    config_version = models.PositiveIntegerField(default=1)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tenants"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.slug})"

    def save(self, *args, **kwargs):
        if not self.short_code:
            self.short_code = self.slug[:16].upper()
        super().save(*args, **kwargs)


class TenantRole(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="roles")
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    permissions = models.ManyToManyField(
        Permission,
        blank=True,
        related_name="tenant_roles",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "tenant_roles"
        constraints = [
            models.UniqueConstraint(
                fields=("tenant", "name"),
                name="uniq_tenant_role_name",
            )
        ]

    def __str__(self):
        return self.name


class TenantMembership(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="tenant_memberships",
    )
    roles = models.ManyToManyField(TenantRole, blank=True, related_name="memberships")
    granted_permissions = models.ManyToManyField(
        Permission,
        blank=True,
        related_name="granted_tenant_memberships",
    )
    denied_permissions = models.ManyToManyField(
        Permission,
        blank=True,
        related_name="denied_tenant_memberships",
    )
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)
    is_tenant_admin = models.BooleanField(default=False)
    joined_at = models.DateTimeField(auto_now_add=True)
    last_accessed_at = models.DateTimeField(null=True, blank=True)
    token_version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "tenant_memberships"
        constraints = [
            models.UniqueConstraint(
                fields=("tenant", "user"),
                name="uniq_tenant_membership_user",
            ),
            models.UniqueConstraint(
                fields=("user",),
                condition=models.Q(is_default=True),
                name="uniq_default_tenant_membership_per_user",
            ),
        ]

    def __str__(self):
        return f"{self.user} @ {self.tenant}"

    def revoke(self):
        self.is_active = False
        self.token_version += 1
        self.save(update_fields=["is_active", "token_version"])

    def touch(self):
        self.last_accessed_at = timezone.now()
        self.save(update_fields=["last_accessed_at"])

    def has_permission(self, permission):
        permission_id = permission.pk if isinstance(permission, Permission) else permission
        if self.denied_permissions.filter(pk=permission_id).exists():
            return False
        if self.granted_permissions.filter(pk=permission_id).exists():
            return True
        return self.roles.filter(permissions__pk=permission_id).exists()


class PlatformAudit(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="platform_audit_actions",
    )
    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_events",
    )
    action = models.CharField(max_length=100)
    target_type = models.CharField(max_length=100, blank=True)
    target_id = models.CharField(max_length=100, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "platform_audit"
        ordering = ["-created_at"]


class TenantInvitation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.CASCADE,
        related_name="invitations",
    )
    email = models.EmailField()
    role_name = models.CharField(max_length=150, blank=True)
    is_tenant_admin = models.BooleanField(default=False)
    token_sha256 = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="accepted_tenant_invitations",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_tenant_invitations",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "tenant_invitations"
        ordering = ["-created_at"]

    @classmethod
    def issue(cls, *, tenant, email, role_name, is_tenant_admin, created_by, days=7):
        token = secrets.token_urlsafe(32)
        invitation = cls.objects.create(
            tenant=tenant,
            email=email.lower(),
            role_name=role_name,
            is_tenant_admin=is_tenant_admin,
            token_sha256=hashlib.sha256(token.encode()).hexdigest(),
            expires_at=timezone.now() + timezone.timedelta(days=days),
            created_by=created_by,
        )
        return invitation, token

    @classmethod
    def digest(cls, token):
        return hashlib.sha256(token.encode()).hexdigest()
