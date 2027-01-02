from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings
from django.contrib.auth.models import Permission
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from .models import Tenant, TenantMembership, TenantRole
from .context import tenant_context


User = get_user_model()


class TenantIdentityTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="alice", password="password123")
        self.mt, _ = Tenant.objects.get_or_create(
            slug="manish-traders",
            defaults={
                "name": "Manish Traders",
                "short_code": "MT",
                "timezone": "Asia/Kolkata",
            },
        )
        self.other = Tenant.objects.create(
            name="Other Shop",
            slug="other-shop",
            short_code="OS",
        )

    def test_login_selects_default_workspace_and_scopes_tokens(self):
        TenantMembership.objects.create(
            tenant=self.mt,
            user=self.user,
            is_default=True,
        )
        TenantMembership.objects.create(tenant=self.other, user=self.user)

        response = self.client.post(
            "/api/v1/auth/login/",
            {"username": self.user.username, "password": "password123"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["workspace"]["slug"], self.mt.slug)
        self.assertEqual(len(response.data["workspaces"]), 2)
        access = AccessToken(response.data["access"])
        refresh = RefreshToken(response.data["refresh"])
        self.assertEqual(access["tenant_id"], str(self.mt.id))
        self.assertEqual(refresh["tenant_id"], str(self.mt.id))
        self.assertEqual(access["tenant_slug"], self.mt.slug)

    def test_workspace_switch_rechecks_membership_and_emits_new_scope(self):
        TenantMembership.objects.create(tenant=self.mt, user=self.user, is_default=True)
        TenantMembership.objects.create(tenant=self.other, user=self.user)
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            f"/api/v1/workspaces/{self.other.id}/switch/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            AccessToken(response.data["access"])["tenant_id"],
            str(self.other.id),
        )

    def test_workspace_switch_rejects_foreign_membership_without_disclosure(self):
        TenantMembership.objects.create(tenant=self.mt, user=self.user)
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            f"/api/v1/workspaces/{self.other.id}/switch/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_revoked_membership_rejects_scoped_authentication(self):
        membership = TenantMembership.objects.create(tenant=self.mt, user=self.user)
        refresh = RefreshToken.for_user(self.user)
        refresh["tenant_id"] = str(self.mt.id)
        refresh["membership_version"] = membership.token_version
        refresh["tenant_version"] = self.mt.config_version
        membership.is_active = False
        membership.save(update_fields=["is_active"])
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}",
        )

        response = self.client.get("/api/v1/auth/me/")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_password_change_revokes_tenant_access_and_refresh_tokens(self):
        membership = TenantMembership.objects.create(tenant=self.mt, user=self.user)
        from .tokens import issue_tenant_tokens

        tokens = issue_tenant_tokens(self.user, membership)
        self.user.set_password("Replacement!Password-927")
        self.user.save(update_fields=["password"])
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {tokens['access']}",
        )

        self.assertEqual(
            self.client.get("/api/v1/auth/me/").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        refresh = self.client.post(
            "/api/v1/auth/refresh/",
            {"refresh": tokens["refresh"]},
            format="json",
        )
        self.assertEqual(refresh.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_legacy_token_resolves_only_for_sole_active_mt_membership(self):
        TenantMembership.objects.create(tenant=self.mt, user=self.user)
        legacy = AccessToken.for_user(self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {legacy}")

        self.assertEqual(
            self.client.get("/api/v1/auth/me/").status_code,
            status.HTTP_200_OK,
        )

        TenantMembership.objects.create(tenant=self.other, user=self.user)
        self.assertEqual(
            self.client.get("/api/v1/auth/me/").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )


class TenantPermissionTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="manager", password="password123")
        self.tenant = Tenant.objects.create(name="Tenant A", slug="tenant-a")
        self.membership = TenantMembership.objects.create(
            tenant=self.tenant,
            user=self.user,
            is_default=True,
        )
        self.role = TenantRole.objects.create(name="Book manager", tenant=self.tenant)

    def test_membership_role_and_override_permissions_are_tenant_scoped(self):
        grant = Permission.objects.filter(
            content_type__app_label="core",
            codename="add_customnavlink",
        ).first()
        self.role.permissions.add(grant)
        self.membership.roles.add(self.role)

        self.assertTrue(self.membership.has_permission(grant))
        self.membership.denied_permissions.add(grant)
        self.assertFalse(self.membership.has_permission(grant))

    def test_cannot_attach_role_from_another_tenant(self):
        other = Tenant.objects.create(name="Tenant B", slug="tenant-b")
        foreign_role = TenantRole.objects.create(name="Book manager", tenant=other)

        with self.assertRaises(ValueError):
            self.membership.roles.add(foreign_role)


class PlatformOnboardingTests(APITestCase):
    def setUp(self):
        self.platform_user = User.objects.create_superuser(
            username="platform",
            password="password123",
            email="platform@example.com",
        )
        self.tenant_admin = User.objects.create_user(
            username="tenant-admin",
            password="password123",
            is_staff=False,
        )
        self.existing_tenant = Tenant.objects.create(
            name="Existing",
            slug="existing",
        )
        TenantMembership.objects.create(
            tenant=self.existing_tenant,
            user=self.tenant_admin,
            is_tenant_admin=True,
        )

    def test_platform_operator_can_onboard_tenant_atomically(self):
        self.client.force_authenticate(user=self.platform_user)

        response = self.client.post(
            "/api/v1/platform/tenants/",
            {
                "name": "New Client",
                "slug": "new-client",
                "short_code": "NC",
                "timezone": "Asia/Kolkata",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        tenant = Tenant.objects.get(slug="new-client")
        self.assertFalse(tenant.is_active)
        self.assertIsNotNone(tenant.onboarding_started_at)

    def test_tenant_admin_cannot_create_or_deboard_other_tenants(self):
        self.client.force_authenticate(user=self.tenant_admin)

        create = self.client.post(
            "/api/v1/platform/tenants/",
            {"name": "Forbidden", "slug": "forbidden"},
            format="json",
        )
        deboard = self.client.post(
            f"/api/v1/platform/tenants/{self.existing_tenant.id}/deboard/",
            {},
            format="json",
        )

        self.assertEqual(create.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(deboard.status_code, status.HTTP_403_FORBIDDEN)

    def test_open_registration_is_disabled(self):
        response = self.client.post(
            "/api/v1/auth/register/",
            {
                "username": "open-registration",
                "email": "new@example.com",
                "password": "Purple!Orchid-927",
                "password2": "password123",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    @override_settings(TENANT_BIND_LEGACY_SINGLE=False)
    def test_superuser_can_obtain_platform_only_session_without_membership(self):
        platform_only = User.objects.create_superuser(
            username="standalone-platform",
            password="password123",
            email="standalone@example.com",
        )

        login = self.client.post(
            "/api/v1/auth/login/",
            {
                "username": platform_only.username,
                "password": "password123",
            },
            format="json",
        )

        self.assertEqual(login.status_code, status.HTTP_200_OK)
        token = AccessToken(login.data["access"])
        self.assertTrue(token["platform"])
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {login.data['access']}",
        )
        self.assertEqual(
            self.client.get("/api/v1/platform/tenants/").status_code,
            status.HTTP_200_OK,
        )


class TenantModelIsolationTests(APITestCase):
    def setUp(self):
        from backend.locations.models import Store

        self.tenant_a = Tenant.objects.get(slug="manish-traders")
        self.tenant_b = Tenant.objects.create(name="Tenant B", slug="tenant-b")
        self.store_a = Store.objects.create(
            tenant=self.tenant_a,
            name="A",
            code="SHARED",
        )
        self.store_b = Store.objects.create(
            tenant=self.tenant_b,
            name="B",
            code="SHARED",
        )

    def test_default_manager_only_returns_current_tenant(self):
        from backend.locations.models import Store

        with tenant_context(self.tenant_a):
            self.assertEqual(list(Store.objects.all()), [self.store_a])
        with tenant_context(self.tenant_b):
            self.assertEqual(list(Store.objects.all()), [self.store_b])
        self.assertEqual(Store.all_tenants.count(), 2)

    def test_cross_tenant_relation_is_rejected_on_save(self):
        from django.core.exceptions import ValidationError
        from backend.inventory.models import Stock
        from backend.catalog.models import Category, Product

        category = Category.objects.create(tenant=self.tenant_a, name="Category")
        product = Product.objects.create(
            tenant=self.tenant_a,
            name="Product",
            category=category,
        )

        with self.assertRaisesMessage(
            ValidationError,
            "Related object belongs to another tenant.",
        ):
            Stock.objects.create(
                tenant=self.tenant_a,
                product=product,
                store=self.store_b,
                quantity=1,
            )

    def test_authenticated_tenant_cannot_read_foreign_store_id(self):
        user = User.objects.create_user(username="tenant-user", password="password123")
        membership = TenantMembership.objects.create(
            tenant=self.tenant_a,
            user=user,
            is_default=True,
        )
        refresh = RefreshToken.for_user(user)
        refresh["tenant_id"] = str(self.tenant_a.id)
        refresh["membership_version"] = membership.token_version
        refresh["tenant_version"] = self.tenant_a.config_version
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh.access_token}")

        response = self.client.get(f"/api/v1/stores/{self.store_b.pk}/")

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_production_manager_fails_closed_without_tenant_context(self):
        from django.test import override_settings
        from backend.locations.models import Store

        with override_settings(TENANT_FAIL_CLOSED=True):
            with self.assertRaisesMessage(
                ImproperlyConfigured,
                "requires an explicit tenant context",
            ):
                Store.objects.all()

    def test_barcode_cache_keys_are_partitioned_by_tenant(self):
        from backend.catalog.barcode_cache import (
            cache_barcode_data,
            get_cached_barcode,
        )
        from backend.catalog.models import Barcode, Category, Product

        products = []
        for tenant, name in (
            (self.tenant_a, "Product A"),
            (self.tenant_b, "Product B"),
        ):
            category = Category.objects.create(tenant=tenant, name=f"{name} Category")
            product = Product.objects.create(
                tenant=tenant,
                name=name,
                category=category,
            )
            products.append(product)
        barcode_a = Barcode.objects.create(
            tenant=self.tenant_a,
            product=products[0],
            barcode="SAME-BARCODE",
        )
        barcode_b = Barcode.objects.create(
            tenant=self.tenant_b,
            product=products[1],
            barcode="SAME-BARCODE",
        )

        with tenant_context(self.tenant_a):
            cache_barcode_data(barcode_a)
        with tenant_context(self.tenant_b):
            cache_barcode_data(barcode_b)
            cached_b = get_cached_barcode("SAME-BARCODE")
        with tenant_context(self.tenant_a):
            cached_a = get_cached_barcode("SAME-BARCODE")

        self.assertEqual(cached_a["product"]["name"], "Product A")
        self.assertEqual(cached_b["product"]["name"], "Product B")


class TenantInvitationTests(APITestCase):
    def setUp(self):
        self.platform_user = User.objects.create_superuser(
            username="platform-invites",
            password="password123",
            email="platform@example.com",
        )
        self.tenant = Tenant.objects.create(
            name="Invited Client",
            slug="invited-client",
            is_active=False,
        )

    def test_platform_operator_creates_and_accepts_single_use_invitation(self):
        self.client.force_authenticate(user=self.platform_user)
        invitation_response = self.client.post(
            f"/api/v1/platform/tenants/{self.tenant.id}/invitations/",
            {
                "email": "owner@example.com",
                "role_name": "TenantAdmin",
                "is_tenant_admin": True,
            },
            format="json",
        )
        self.assertEqual(
            invitation_response.status_code,
            status.HTTP_201_CREATED,
        )
        token = invitation_response.data["token"]
        self.client.force_authenticate(user=None)

        accepted = self.client.post(
            "/api/v1/auth/accept-invitation/",
            {
                "token": token,
                "username": "new-owner",
                "password": "Purple!Orchid-928",
                "email": "owner@example.com",
            },
            format="json",
        )

        self.assertEqual(accepted.status_code, status.HTTP_201_CREATED)
        user = User.objects.get(username="new-owner")
        membership = TenantMembership.objects.get(tenant=self.tenant, user=user)
        self.assertTrue(membership.is_tenant_admin)
        self.assertTrue(
            membership.roles.filter(name="TenantAdmin", tenant=self.tenant).exists()
        )

        replay = self.client.post(
            "/api/v1/auth/accept-invitation/",
            {
                "token": token,
                "username": "replay",
                "password": "password123",
                "email": "owner@example.com",
            },
            format="json",
        )
        self.assertEqual(replay.status_code, status.HTTP_400_BAD_REQUEST)


class TenantReportIsolationTests(APITestCase):
    def setUp(self):
        from backend.locations.models import Store
        from backend.pos.models import Invoice

        self.user = User.objects.create_user(
            username="report-user",
            password="password123",
        )
        self.tenant_a = Tenant.objects.get(slug="manish-traders")
        self.tenant_b = Tenant.objects.create(name="Tenant B Reports", slug="tenant-b-reports")
        self.membership_a = TenantMembership.objects.create(
            tenant=self.tenant_a,
            user=self.user,
            is_default=True,
        )
        self.membership_b = TenantMembership.objects.create(
            tenant=self.tenant_b,
            user=self.user,
        )
        store_a = Store.objects.create(
            tenant=self.tenant_a,
            name="A",
            code="REPORT-A",
        )
        store_b = Store.objects.create(
            tenant=self.tenant_b,
            name="B",
            code="REPORT-B",
        )
        Invoice.objects.create(
            tenant=self.tenant_a,
            invoice_number="REPORT-001",
            store=store_a,
            status="paid",
            total="100.00",
            subtotal="100.00",
            created_by=self.user,
        )
        Invoice.objects.create(
            tenant=self.tenant_b,
            invoice_number="REPORT-001",
            store=store_b,
            status="paid",
            total="900.00",
            subtotal="900.00",
            created_by=self.user,
        )

    def token_for(self, tenant):
        from .tokens import issue_tenant_tokens

        membership = TenantMembership.objects.get(tenant=tenant, user=self.user)
        return issue_tenant_tokens(self.user, membership)["access"]

    def test_report_totals_are_partitioned_by_token_workspace(self):
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {self.token_for(self.tenant_a)}"
        )
        report_a = self.client.get("/api/v1/reports/sales-summary/")
        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {self.token_for(self.tenant_b)}"
        )
        report_b = self.client.get("/api/v1/reports/sales-summary/")

        self.assertEqual(report_a.status_code, status.HTTP_200_OK)
        self.assertEqual(report_b.status_code, status.HTTP_200_OK)
        self.assertEqual(report_a.data["summary"]["total_sales"], 100.0)
        self.assertEqual(report_b.data["summary"]["total_sales"], 900.0)
        self.assertEqual(report_a.data["summary"]["total_invoices"], 1)
        self.assertEqual(report_b.data["summary"]["total_invoices"], 1)
