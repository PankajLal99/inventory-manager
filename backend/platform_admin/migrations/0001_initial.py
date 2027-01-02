import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def adopt_manish_traders(apps, schema_editor):
    User = apps.get_model("core", "User")
    Group = apps.get_model("auth", "Group")
    Tenant = apps.get_model("platform_admin", "Tenant")
    TenantRole = apps.get_model("platform_admin", "TenantRole")
    TenantMembership = apps.get_model("platform_admin", "TenantMembership")

    tenant, _ = Tenant.objects.get_or_create(
        slug="manish-traders",
        defaults={
            "name": "Manish Traders",
            "short_code": "MT",
            "is_active": True,
            "currency": "INR",
            "timezone": "Asia/Kolkata",
        },
    )
    for group in Group.objects.all():
        TenantRole.objects.get_or_create(tenant=tenant, name=group.name)
    for user in User.objects.all():
        membership, _ = TenantMembership.objects.get_or_create(
            tenant=tenant,
            user=user,
            defaults={"is_default": True, "is_tenant_admin": user.is_staff},
        )
        role_names = list(user.groups.values_list("name", flat=True))
        roles = TenantRole.objects.filter(tenant=tenant, name__in=role_names)
        membership.roles.add(*roles)


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("core", "0005_custom_nav_link"),
        ("auth", "0012_alter_user_first_name_max_length"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Tenant",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=150)),
                ("slug", models.SlugField(max_length=80, unique=True)),
                ("short_code", models.CharField(blank=True, max_length=16, unique=True)),
                ("legal_name", models.CharField(blank=True, max_length=200)),
                ("primary_contact_name", models.CharField(blank=True, max_length=150)),
                ("primary_contact_email", models.EmailField(blank=True, max_length=254)),
                ("currency", models.CharField(default="INR", max_length=3)),
                ("timezone", models.CharField(default="Asia/Kolkata", max_length=64)),
                ("is_active", models.BooleanField(default=True)),
                ("onboarding_started_at", models.DateTimeField(blank=True, null=True)),
                ("activated_at", models.DateTimeField(blank=True, null=True)),
                ("deboarded_at", models.DateTimeField(blank=True, null=True)),
                ("config_version", models.PositiveIntegerField(default=1)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "tenants", "ordering": ["name"]},
        ),
        migrations.CreateModel(
            name="TenantRole",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=150)),
                ("description", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="roles", to="platform_admin.tenant")),
                ("permissions", models.ManyToManyField(blank=True, related_name="tenant_roles", to="auth.permission")),
            ],
            options={
                "db_table": "tenant_roles",
                "constraints": [models.UniqueConstraint(fields=("tenant", "name"), name="uniq_tenant_role_name")],
            },
        ),
        migrations.CreateModel(
            name="TenantMembership",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("is_active", models.BooleanField(default=True)),
                ("is_default", models.BooleanField(default=False)),
                ("is_tenant_admin", models.BooleanField(default=False)),
                ("joined_at", models.DateTimeField(auto_now_add=True)),
                ("last_accessed_at", models.DateTimeField(blank=True, null=True)),
                ("token_version", models.PositiveIntegerField(default=1)),
                ("denied_permissions", models.ManyToManyField(blank=True, related_name="denied_tenant_memberships", to="auth.permission")),
                ("granted_permissions", models.ManyToManyField(blank=True, related_name="granted_tenant_memberships", to="auth.permission")),
                ("roles", models.ManyToManyField(blank=True, related_name="memberships", to="platform_admin.tenantrole")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="memberships", to="platform_admin.tenant")),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="tenant_memberships", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "db_table": "tenant_memberships",
                "constraints": [
                    models.UniqueConstraint(fields=("tenant", "user"), name="uniq_tenant_membership_user"),
                    models.UniqueConstraint(condition=models.Q(("is_default", True)), fields=("user",), name="uniq_default_tenant_membership_per_user"),
                ],
            },
        ),
        migrations.CreateModel(
            name="PlatformAudit",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("action", models.CharField(max_length=100)),
                ("target_type", models.CharField(blank=True, max_length=100)),
                ("target_id", models.CharField(blank=True, max_length=100)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="platform_audit_actions", to=settings.AUTH_USER_MODEL)),
                ("tenant", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="audit_events", to="platform_admin.tenant")),
            ],
            options={"db_table": "platform_audit", "ordering": ["-created_at"]},
        ),
        migrations.RunPython(adopt_manish_traders, migrations.RunPython.noop),
    ]
