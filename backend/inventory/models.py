from django.db import models
from decimal import Decimal
from backend.catalog.models import Product, ProductVariant
from backend.locations.models import Store, Warehouse
from backend.core.models import TenantModel


class Stock(TenantModel):
    """Stock entries per product/variant/location"""
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='stock_entries')
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='stock_entries',
    )
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='stock_entries', null=True, blank=True)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE, related_name='stock_entries', null=True, blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal('0.000'))
    reserved_quantity = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal('0.000'))
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        """Validate that at least one location (store or warehouse) is specified"""
        from django.core.exceptions import ValidationError
        if not self.store and not self.warehouse:
            raise ValidationError('Stock entry must have either a store or warehouse')
    
    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    class Meta:
        db_table = 'stock'
        # UniqueConstraint handles nullable fields better than unique_together
        constraints = [
            models.UniqueConstraint(
                fields=['tenant', 'product', 'variant', 'store', 'warehouse'],
                name='unique_stock_product_variant_store_warehouse',
            ),
        ]
        indexes = [
            models.Index(fields=['product', 'store'], name='idx_stock_product_store'),
            models.Index(fields=['product', 'warehouse'], name='idx_stock_product_warehouse'),
            models.Index(fields=['store'], name='idx_stock_store'),
        ]


class StockBatch(TenantModel):
    """Batches for products with expiry tracking"""
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='batches')
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='batches',
    )
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='batches', null=True, blank=True)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE, related_name='batches', null=True, blank=True)
    batch_number = models.CharField(max_length=100)
    expiry_date = models.DateField(null=True, blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal('0.000'))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'stock_batches'
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'product', 'variant', 'store', 'warehouse', 'batch_number'),
                name='uniq_stock_batch_tenant_location',
            ),
        ]


class StockAdjustment(TenantModel):
    """Stock adjustments (in/out)"""
    ADJUSTMENT_TYPE_CHOICES = [
        ('in', 'Stock In'),
        ('out', 'Stock Out'),
    ]

    REASON_CHOICES = [
        ('damaged', 'Damaged'),
        ('expired', 'Expired'),
        ('found', 'Found'),
        ('theft', 'Theft'),
        ('correction', 'Correction'),
        ('other', 'Other'),
    ]

    adjustment_type = models.CharField(max_length=10, choices=ADJUSTMENT_TYPE_CHOICES)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='adjustments')
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='adjustments',
    )
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='adjustments', null=True, blank=True)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE, related_name='adjustments', null=True, blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    reason = models.CharField(max_length=50, choices=REASON_CHOICES)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey('core.User', on_delete=models.SET_NULL, null=True, related_name='stock_adjustments')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'stock_adjustments'


class StockTransfer(TenantModel):
    """Stock transfers between locations"""
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('in_transit', 'In Transit'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]

    transfer_number = models.CharField(max_length=100)
    from_store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='transfers_from', null=True, blank=True)
    from_warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE, related_name='transfers_from', null=True, blank=True)
    to_store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='transfers_to', null=True, blank=True)
    to_warehouse = models.ForeignKey(Warehouse, on_delete=models.CASCADE, related_name='transfers_to', null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey('core.User', on_delete=models.SET_NULL, null=True, related_name='stock_transfers')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'stock_transfers'
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'transfer_number'),
                name='uniq_stock_transfer_tenant_number',
            ),
        ]


class StockTransferItem(TenantModel):
    """Items in a stock transfer"""
    transfer = models.ForeignKey(StockTransfer, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='transfer_items')
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='transfer_items',
    )
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    received_quantity = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal('0.000'))

    class Meta:
        db_table = 'stock_transfer_items'


class ProductStockSummary(TenantModel):
    """Read-only database VIEW (`product_stock_summary_view`) for ultra-fast barcode-based stock queries."""
    product_id = models.IntegerField(primary_key=True)
    product_name = models.CharField(max_length=255)
    sku = models.CharField(max_length=100, blank=True)
    category_id = models.IntegerField(null=True, blank=True)
    category_name = models.CharField(max_length=255, blank=True)
    brand_id = models.IntegerField(null=True, blank=True)
    brand_name = models.CharField(max_length=255, blank=True)
    track_inventory = models.BooleanField(default=True)
    low_stock_threshold = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(null=True, blank=True)
    total_stock = models.IntegerField(default=0)
    sold_count = models.IntegerField(default=0)
    defective_count = models.IntegerField(default=0)
    in_cart_count = models.IntegerField(default=0)
    shop_allocated = models.DecimalField(max_digits=14, decimal_places=3, default=Decimal('0.000'))
    warehouse_allocated = models.DecimalField(max_digits=14, decimal_places=3, default=Decimal('0.000'))
    available_quantity = models.DecimalField(max_digits=14, decimal_places=3, default=Decimal('0.000'))
    warehouse_stock = models.DecimalField(max_digits=14, decimal_places=3, default=Decimal('0.000'))
    purchase_price = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    selling_price = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal('0.00'))
    stock_status = models.CharField(max_length=20)

    class Meta:
        managed = False
        db_table = 'product_stock_summary_view'
