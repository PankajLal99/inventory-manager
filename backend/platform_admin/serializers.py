from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from .models import PlatformAudit, Tenant, TenantMembership, TenantRole


class TenantSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tenant
        fields = (
            "id",
            "name",
            "slug",
            "short_code",
            "legal_name",
            "primary_contact_name",
            "primary_contact_email",
            "currency",
            "timezone",
            "is_active",
            "onboarding_started_at",
            "activated_at",
            "deboarded_at",
            "config_version",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "is_active",
            "onboarding_started_at",
            "activated_at",
            "deboarded_at",
            "config_version",
            "created_at",
            "updated_at",
        )

    @transaction.atomic
    def create(self, validated_data):
        tenant = Tenant.objects.create(
            **validated_data,
            is_active=False,
            onboarding_started_at=timezone.now(),
        )
        PlatformAudit.objects.create(
            actor=self.context["request"].user,
            tenant=tenant,
            action="tenant_onboard_started",
            target_type="tenant",
            target_id=str(tenant.id),
        )
        return tenant


class TenantRoleSerializer(serializers.ModelSerializer):
    class Meta:
        model = TenantRole
        fields = ("id", "name", "description", "created_at")
        read_only_fields = ("id", "created_at")


class TenantMembershipSerializer(serializers.ModelSerializer):
    user_id = serializers.IntegerField(source="user.pk", read_only=True)
    username = serializers.CharField(source="user.username", read_only=True)
    email = serializers.EmailField(source="user.email", read_only=True)
    roles = TenantRoleSerializer(many=True, read_only=True)

    class Meta:
        model = TenantMembership
        fields = (
            "id",
            "tenant",
            "user_id",
            "username",
            "email",
            "roles",
            "is_active",
            "is_default",
            "is_tenant_admin",
            "joined_at",
            "last_accessed_at",
            "token_version",
        )
        read_only_fields = (
            "id",
            "tenant",
            "user_id",
            "username",
            "email",
            "roles",
            "joined_at",
            "last_accessed_at",
            "token_version",
        )


class PlatformAuditSerializer(serializers.ModelSerializer):
    actor_username = serializers.CharField(source="actor.username", read_only=True)
    tenant_slug = serializers.CharField(source="tenant.slug", read_only=True)

    class Meta:
        model = PlatformAudit
        fields = (
            "id",
            "action",
            "target_type",
            "target_id",
            "metadata",
            "created_at",
            "actor_username",
            "tenant",
            "tenant_slug",
        )
