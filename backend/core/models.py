import os
import uuid

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

from backend.core.storage import CustomNavLogoStorage


def custom_nav_logo_upload(instance, filename):
    ext = os.path.splitext(filename or '')[1].lower() or '.png'
    if ext not in {'.jpg', '.jpeg', '.png', '.webp', '.gif'}:
        ext = '.png'
    return f'tenants/{instance.tenant_id}/custom-nav/{uuid.uuid4().hex}{ext}'


class SoftDeleteQuerySet(models.QuerySet):
    """Bulk soft-delete: set deleted_at instead of removing rows."""

    def delete(self):
        count = self.update(deleted_at=timezone.now())
        return count, {self.model._meta.label: count}

    def for_tenant(self, tenant):
        return self.filter(tenant_id=getattr(tenant, 'pk', tenant))


class SoftDeleteManager(models.Manager):
    def get_queryset(self):
        queryset = SoftDeleteQuerySet(self.model, using=self._db).filter(
            deleted_at__isnull=True,
        )
        return _scope_tenant_queryset(queryset, self.model)


class AllObjectsManager(models.Manager):
    """Unfiltered queryset; use for admin, hard purge, or uniqueness checks across all rows."""

    def get_queryset(self):
        return _scope_tenant_queryset(super().get_queryset(), self.model)


class TenantAllManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset()


class TenantManager(models.Manager):
    def get_queryset(self):
        return _scope_tenant_queryset(super().get_queryset(), self.model)

    def for_tenant(self, tenant):
        return super().get_queryset().filter(
            tenant_id=getattr(tenant, 'pk', tenant),
        )


def _scope_tenant_queryset(queryset, model):
    if not any(field.name == 'tenant' for field in model._meta.fields):
        return queryset
    from backend.platform_admin.context import get_current_tenant_id

    tenant_id = get_current_tenant_id()
    if tenant_id:
        return queryset.filter(tenant_id=tenant_id)
    from django.conf import settings

    if getattr(settings, 'TENANT_FAIL_CLOSED', False):
        from django.core.exceptions import ImproperlyConfigured

        raise ImproperlyConfigured(
            f'{model._meta.label} requires an explicit tenant context.'
        )
    return queryset


class SoftDeleteModel(models.Model):
    """Rows stay in the DB; default manager hides deleted rows."""

    deleted_at = models.DateTimeField(null=True, blank=True, db_index=True)

    objects = SoftDeleteManager()
    all_objects = AllObjectsManager()

    class Meta:
        abstract = True

    def delete(self, using=None, keep_parents=False, hard: bool = False):
        if hard:
            return super().delete(using=using, keep_parents=keep_parents)
        self.deleted_at = timezone.now()
        self.save(update_fields=['deleted_at'])


class TenantModel(models.Model):
    tenant = models.ForeignKey(
        'platform_admin.Tenant',
        on_delete=models.PROTECT,
        related_name='%(app_label)s_%(class)s_rows',
        null=False,
        blank=False,
        db_index=True,
    )
    objects = TenantManager()
    all_tenants = TenantAllManager()

    class Meta:
        abstract = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.tenant_id is None:
            self.tenant_id = _compatibility_tenant_id()

    def save(self, *args, **kwargs):
        if self.tenant_id is None:
            self.tenant_id = _compatibility_tenant_id()
        self._validate_tenant_relations()
        super().save(*args, **kwargs)

    def _validate_tenant_relations(self):
        if self.tenant_id is None:
            return
        for field in self._meta.concrete_fields:
            if not field.is_relation or not field.many_to_one or field.name == 'tenant':
                continue
            related = getattr(field.model, field.name, None)
            if related is None:
                continue
            related_id = getattr(self, f'{field.name}_id')
            if related_id is None:
                continue
            tenant_attr = getattr(field.remote_field.model, 'tenant_id', None)
            if tenant_attr is None:
                continue
            related_tenant_id = field.remote_field.model._base_manager.filter(
                pk=related_id,
            ).values_list('tenant_id', flat=True).first()
            if related_tenant_id is not None and related_tenant_id != self.tenant_id:
                from django.core.exceptions import ValidationError

                raise ValidationError(
                    {field.name: 'Related object belongs to another tenant.'}
                )


class TenantSoftDeleteModel(SoftDeleteModel):
    tenant = models.ForeignKey(
        'platform_admin.Tenant',
        on_delete=models.PROTECT,
        related_name='%(app_label)s_%(class)s_rows',
        null=False,
        blank=False,
        db_index=True,
    )
    all_tenants = TenantAllManager()

    class Meta:
        abstract = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.tenant_id is None:
            self.tenant_id = _compatibility_tenant_id()

    def save(self, *args, **kwargs):
        if self.tenant_id is None:
            self.tenant_id = _compatibility_tenant_id()
        TenantModel._validate_tenant_relations(self)
        super().save(*args, **kwargs)


def _compatibility_tenant_id():
    from backend.platform_admin.context import get_current_tenant

    tenant = get_current_tenant()
    if tenant is not None:
        return tenant.pk
    from django.conf import settings

    if not getattr(settings, 'TENANT_BIND_LEGACY_SINGLE', False):
        return None
    from backend.platform_admin.models import Tenant

    active = Tenant.objects.filter(is_active=True)
    if active.count() == 1:
        return active.values_list('pk', flat=True).first()
    tenant_id = Tenant.objects.filter(slug='manish-traders', is_active=True).values_list(
        'pk',
        flat=True,
    ).first()
    if tenant_id:
        return tenant_id
    tenant, _ = Tenant.objects.get_or_create(
        slug='manish-traders',
        defaults={
            'name': 'Manish Traders',
            'short_code': 'MT',
            'is_active': True,
        },
    )
    return tenant.pk


class User(AbstractUser):
    """Extended user model with additional fields"""
    phone = models.CharField(max_length=20, blank=True, null=True)
    # Temporarily commented out until migrations are run - uncomment after running migrations
    # store = models.ForeignKey('locations.Store', on_delete=models.SET_NULL, null=True, blank=True, related_name='users')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'users'


class Setting(TenantModel):
    """System settings"""
    key = models.CharField(max_length=100)
    value = models.TextField()
    description = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.key

    class Meta:
        db_table = 'settings'
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'key'),
                name='uniq_setting_tenant_key',
            ),
        ]


class CustomNavLink(TenantModel):
    """Admin-configured sidebar shortcuts that open in a new tab."""

    name = models.CharField(max_length=100)
    url = models.URLField(max_length=500)
    logo = models.ImageField(
        storage=CustomNavLogoStorage(),
        upload_to=custom_nav_logo_upload,
        blank=True,
        null=True,
    )
    users = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='custom_nav_links',
    )
    groups = models.ManyToManyField(
        'auth.Group',
        blank=True,
        related_name='custom_nav_links',
    )
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'custom_nav_links'
        ordering = ['sort_order', 'name']

    def __str__(self):
        return self.name


class AuditLog(TenantModel):
    """Audit log for critical operations"""
    ACTION_CHOICES = [
        ('create', 'Create'),
        ('update', 'Update'),
        ('delete', 'Delete'),
        ('view', 'View'),
        ('stock_adjust', 'Stock Adjustment'),
        ('price_change', 'Price Change'),
        ('invoice_void', 'Invoice Void'),
        ('invoice_create', 'Invoice Created'),
        ('invoice_edit', 'Invoice Edit Started'),
        ('invoice_update', 'Invoice Updated'),
        ('invoice_checkout', 'Invoice Checkout'),
        ('payment_add', 'Payment Added'),
        ('return', 'Return'),
        ('refund', 'Refund'),
        ('cart_add', 'Add to Cart'),
        ('cart_remove', 'Remove from Cart'),
        ('cart_checkout', 'Cart Checkout'),
        ('cart_update', 'Cart Update'),
        ('barcode_scan', 'Barcode Scanned'),
        ('barcode_tag_change', 'Barcode Tag Changed'),
        ('stock_purchase', 'Stock Added (Purchase)'),
        ('stock_sale', 'Stock Removed (Sale)'),
        ('replacement_create', 'Replacement Created'),
        ('replacement_replace', 'Item Replaced'),
        ('replacement_return', 'Item Returned'),
        ('replacement_defective', 'Item Marked Defective'),
    ]

    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='audit_logs')
    action = models.CharField(max_length=50, choices=ACTION_CHOICES)
    model_name = models.CharField(max_length=100)
    object_id = models.CharField(max_length=100)
    object_name = models.CharField(max_length=255, blank=True, null=True, help_text="Human-readable name of the object (e.g., product name, invoice number)")
    object_reference = models.CharField(max_length=255, blank=True, null=True, help_text="Reference identifier (e.g., invoice number, cart number, purchase number)")
    barcode = models.CharField(max_length=1000, blank=True, null=True, help_text="Barcode/SKU if applicable (can contain multiple comma-separated barcodes)")
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'audit_logs'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['-created_at']),
            models.Index(fields=['action']),
            models.Index(fields=['model_name']),
            models.Index(fields=['barcode']),
            models.Index(fields=['object_reference']),
        ]
