from django.db import models
from django.utils import timezone
from decimal import Decimal
from backend.catalog.models import Product, ProductVariant
from backend.parties.models import Customer
from backend.locations.models import Store
from backend.pricing.models import Promotion
from backend.core.models import User, TenantModel


class POSSession(TenantModel):
    """POS sessions (optional)"""
    STATUS_CHOICES = [
        ('open', 'Open'),
        ('closed', 'Closed'),
    ]

    session_number = models.CharField(max_length=100)
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='pos_sessions')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='pos_sessions')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='open')
    opening_cash = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    closing_cash = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.session_number

    class Meta:
        db_table = 'pos_sessions'
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'session_number'),
                name='uniq_pos_session_tenant_number',
            ),
        ]


class Cart(TenantModel):
    """POS carts"""
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('held', 'Held'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]
    
    INVOICE_TYPE_CHOICES = [
        ('cash', 'Cash Invoice'),
        ('upi', 'UPI Invoice'),
        ('pending', 'Pending Invoice'),
        ('credit', 'Credit Invoice'),
        ('mixed', 'Mixed Payment (Cash + UPI)'),
    ]

    cart_number = models.CharField(max_length=100)
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='carts')
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name='carts')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    invoice_type = models.CharField(max_length=20, choices=INVOICE_TYPE_CHOICES, default='cash')
    session = models.ForeignKey(POSSession, on_delete=models.SET_NULL, null=True, blank=True, related_name='carts')
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='carts')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    locked = models.BooleanField(default=False)
    pos_trade_ins = models.JSONField(default=list, blank=True)

    def __str__(self):
        return self.cart_number

    class Meta:
        db_table = 'carts'
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'cart_number'),
                name='uniq_cart_tenant_number',
            ),
        ]


class CartItem(TenantModel):
    """Cart items"""
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='cart_items',
    )
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='cart_items',
    )
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    manual_unit_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    applied_promotions = models.ManyToManyField(Promotion, related_name='cart_items', blank=True)
    scanned_barcodes = models.JSONField(default=list, blank=True)  # Store list of scanned barcodes/SKUs
    # barcode -> ISO datetime when each unit was scanned and locked into this cart
    barcode_scanned_at = models.JSONField(default=dict, blank=True)
    # When the line was first added (custom / non-tracked / qty without per-barcode list)
    scanned_at = models.DateTimeField(null=True, blank=True)
    # For custom/other products: cost entered at POS (item not from a real purchase; we still store it in DB)
    purchase_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    class Meta:
        db_table = 'cart_items'
        ordering = ['id']
        indexes = [
            models.Index(fields=['cart', 'product'], name='idx_cartitem_cart_product'),
        ]


class ReplacementCart(TenantModel):
    """Multi-cart persistence and barcode locking for Replacement POS."""
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]
    MODE_CHOICES = [
        ('instant', 'Instant'),
        ('pending', 'Pending'),
    ]
    SETTLEMENT_CHOICES = [
        ('cash', 'Cash'),
        ('upi', 'UPI'),
        ('mixed', 'Mixed'),
        ('credit', 'Credit'),
    ]

    cart_number = models.CharField(max_length=100)
    customer = models.ForeignKey(
        Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name='replacement_carts'
    )
    mode = models.CharField(max_length=20, choices=MODE_CHOICES, default='pending')
    replacement_date = models.DateField(null=True, blank=True)
    settlement_type = models.CharField(max_length=20, choices=SETTLEMENT_CHOICES, default='cash')
    cash_amount = models.CharField(max_length=32, blank=True, default='')
    upi_amount = models.CharField(max_length=32, blank=True, default='')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active', db_index=True)
    locked = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name='replacement_carts'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.cart_number

    class Meta:
        db_table = 'replacement_carts'
        ordering = ['created_at', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'cart_number'),
                name='uniq_replacement_cart_tenant_number',
            ),
        ]


class ReplacementCartItem(TenantModel):
    """Line item in a Replacement POS cart; locks the returned barcode while active."""
    cart = models.ForeignKey(ReplacementCart, on_delete=models.CASCADE, related_name='items')
    original_invoice_item = models.ForeignKey(
        'InvoiceItem', on_delete=models.CASCADE, related_name='replacement_cart_items'
    )
    barcode = models.ForeignKey(
        'catalog.Barcode', on_delete=models.SET_NULL, null=True, blank=True, related_name='replacement_cart_items'
    )
    lookup_input = models.CharField(max_length=255, blank=True, default='')
    return_tag = models.CharField(max_length=20, null=True, blank=True)
    accepted_return_price = models.CharField(max_length=32, blank=True, default='')
    actual_sold_unit_price = models.CharField(max_length=32, blank=True, default='')
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'replacement_cart_items'
        ordering = ['sort_order', 'id']


class Invoice(TenantModel):
    """Invoices"""
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('paid', 'Paid'),
        ('partial', 'Partially Paid'),
        ('credit', 'Credit'),
        ('void', 'Void'),
    ]
    
    INVOICE_TYPE_CHOICES = [
        ('cash', 'Cash Invoice'),
        ('upi', 'UPI Invoice'),
        ('pending', 'Pending Invoice'),
        ('defective', 'Defective Invoice'),
        ('credit', 'Credit Invoice'),
        ('mixed', 'Mixed Payment (Cash + UPI)'),
    ]

    invoice_number = models.CharField(max_length=100)
    cart = models.ForeignKey(Cart, on_delete=models.SET_NULL, null=True, blank=True, related_name='invoices')
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='invoices')
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name='invoices')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    invoice_type = models.CharField(max_length=20, choices=INVOICE_TYPE_CHOICES, default='cash')
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    total = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    paid_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    due_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    applied_promotions = models.ManyToManyField(Promotion, related_name='invoices', blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='invoices')
    created_at = models.DateTimeField(default=timezone.now)  # Set at creation; POS can pass custom invoice date
    updated_at = models.DateTimeField(auto_now=True)
    # Set once when a draft pending invoice is finalized (checkout to sale/credit or mark credit).
    # Used for wholesale dashboard: pending cleared by month (distinct from invoice created_at).
    pending_cleared_at = models.DateTimeField(null=True, blank=True, db_index=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='voided_invoices')
    # Present in some deployments as NOT NULL with default false; keep model aligned.
    is_replacement_return = models.BooleanField(default=False)
    is_edited = models.BooleanField(default=False)
    edited_on = models.DateTimeField(null=True, blank=True)
    # POS checkout: returns/trade-ins applied against prior invoices (same customer), netted on this invoice
    trade_in_credit = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    pos_trade_ins = models.JSONField(null=True, blank=True)
    # Replace Product: list of {invoice_item_id, old_product_name, charge_unit_price, ...} for invoice / print UI
    exchange_snapshots = models.JSONField(null=True, blank=True)
    # Replacement POS return invoice (`is_replacement_return`): mode + provenance helpers
    replacement_mode = models.CharField(max_length=20, blank=True, null=True)
    replacement_date = models.DateField(null=True, blank=True, db_index=True)
    replacement_customer_warning = models.BooleanField(default=False)
    replacement_source_customers = models.JSONField(null=True, blank=True)
    tags = models.ManyToManyField('InvoiceTag', related_name='invoices', blank=True)

    def __str__(self):
        return self.invoice_number

    class Meta:
        db_table = 'invoices'
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'invoice_number'),
                name='uniq_invoice_tenant_number',
            ),
        ]


class InvoiceTag(TenantModel):
    """User-defined labels for invoices (name + color)."""
    name = models.CharField(max_length=50)
    color = models.CharField(max_length=7, default='#3B82F6', help_text='Hex color, e.g. #3B82F6')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    class Meta:
        db_table = 'invoice_tags'
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'name'),
                name='uniq_invoice_tag_tenant_name',
            ),
        ]


class Repair(TenantModel):
    """Repair orders linked to invoices from Repair shops"""
    STATUS_CHOICES = [
        ('received', 'Received'),
        ('work_in_progress', 'Work in Progress'),
        ('done', 'Done'),
        ('delivered', 'Delivered'),
        ('not_repaired', 'Not Repaired'),
        ('cancelled', 'Cancelled'),
    ]

    invoice = models.OneToOneField(Invoice, on_delete=models.CASCADE, related_name='repair', unique=True)
    contact_no = models.CharField(max_length=20, blank=True, help_text='Contact number for repair')
    model_name = models.CharField(max_length=200, help_text='Device model name given for repair')
    description = models.TextField(help_text='Description of the repair issue')
    booking_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, help_text='Booking amount for repair')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='received', help_text='Repair status')
    barcode = models.CharField(max_length=100, db_index=True, help_text='Barcode for tracking repair')
    label_image = models.TextField(blank=True, null=True, help_text='Label image URL (blob URL or base64 data URL)')
    delivery_date = models.DateField(null=True, blank=True, help_text='Expected or actual delivery date')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='repairs_updated')

    def __str__(self):
        return f"Repair {self.barcode} - {self.invoice.invoice_number}"

    @property
    def customer_name(self):
        """Convenience accessor for admin/UI usage."""
        if self.invoice and self.invoice.customer:
            return self.invoice.customer.name
        return ''

    class Meta:
        db_table = 'repairs'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'barcode'),
                name='uniq_repair_tenant_barcode',
            ),
        ]


class InvoiceItem(TenantModel):
    """Invoice items"""
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='invoice_items',
    )
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='invoice_items',
    )
    barcode = models.ForeignKey('catalog.Barcode', on_delete=models.SET_NULL, null=True, blank=True, related_name='invoice_items')
    # Immutable snapshot of Barcode.barcode at sale time so returns/replacements work if FK is cleared or row was recreated.
    sold_barcode_value = models.CharField(max_length=100, blank=True, db_index=True, default='')
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    manual_unit_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    line_total = models.DecimalField(max_digits=10, decimal_places=2)
    # When this unit was scanned into the cart (copied from CartItem at checkout)
    scanned_at = models.DateTimeField(null=True, blank=True)
    # For custom/other products: cost at time of sale (no barcode/purchase); copied from CartItem at checkout
    purchase_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    # Replacement tracking fields
    replaced_quantity = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal('0.000'))
    replaced_at = models.DateTimeField(null=True, blank=True)
    replaced_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='replaced_items')
    # Replacement POS: linkage to originating sale lines (optional FKs — only set on replacement-return invoices)
    original_invoice = models.ForeignKey(
        'Invoice',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+',
    )
    original_invoice_item = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+',
    )
    replacement_return_tag = models.CharField(max_length=20, blank=True, default='')
    accepted_return_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    original_sold_unit_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    actual_sold_unit_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    original_sold_line_total = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    original_invoice_number = models.CharField(max_length=100, blank=True)
    original_customer_name = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = 'invoice_items'
        indexes = [
            models.Index(fields=['barcode'], name='idx_invitem_barcode'),
            models.Index(fields=['invoice', 'barcode'], name='idx_invitem_inv_barcode'),
            models.Index(fields=['invoice', 'product'], name='idx_invitem_inv_product'),
        ]


class Payment(TenantModel):
    """Payments"""
    PAYMENT_METHOD_CHOICES = [
        ('cash', 'Cash'),
        ('card', 'Card'),
        ('upi', 'UPI'),
        ('bank_transfer', 'Bank Transfer'),
        ('credit', 'Credit'),
        ('refund', 'Refund'),
        ('other', 'Other'),
    ]

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='payments')
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    reference = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='payments')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'payments'


class Return(TenantModel):
    """Returns"""
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('completed', 'Completed'),
    ]

    return_number = models.CharField(max_length=100)
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='returns')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    reason = models.TextField()
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='returns')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.return_number

    class Meta:
        db_table = 'returns'
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'return_number'),
                name='uniq_return_tenant_number',
            ),
        ]


class ReturnItem(TenantModel):
    """Return items"""
    return_obj = models.ForeignKey(Return, on_delete=models.CASCADE, related_name='items')
    invoice_item = models.ForeignKey(InvoiceItem, on_delete=models.SET_NULL, null=True, blank=True, related_name='return_items')
    product = models.ForeignKey(
        Product,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='return_items',
    )
    variant = models.ForeignKey(ProductVariant, on_delete=models.SET_NULL, null=True, blank=True, related_name='return_items')
    barcode = models.ForeignKey('catalog.Barcode', on_delete=models.SET_NULL, null=True, blank=True, related_name='return_items')
    product_name = models.CharField(max_length=255, blank=True)
    product_sku = models.CharField(max_length=100, blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    condition = models.CharField(max_length=50)  # e.g., 'saleable', 'damaged', 'expired'
    refund_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))

    class Meta:
        db_table = 'return_items'



class CreditNote(TenantModel):
    """Credit notes for returns"""
    credit_note_number = models.CharField(max_length=100)
    return_obj = models.ForeignKey(Return, on_delete=models.CASCADE, related_name='credit_notes')
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.DecimalField(max_digits=10, decimal_places=3, default=Decimal('0.000'))
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='credit_notes')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.credit_note_number

    class Meta:
        db_table = 'credit_notes'
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'credit_note_number'),
                name='uniq_credit_note_tenant_number',
            ),
        ]


class Exchange(TenantModel):
    """Product exchanges"""
    exchange_number = models.CharField(max_length=100)
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name='exchanges')
    return_obj = models.ForeignKey(Return, on_delete=models.CASCADE, related_name='exchanges', null=True, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='exchanges')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.exchange_number

    class Meta:
        db_table = 'exchanges'
        constraints = [
            models.UniqueConstraint(
                fields=('tenant', 'exchange_number'),
                name='uniq_exchange_tenant_number',
            ),
        ]

class Expenses(TenantModel):
    """
        Expenses -- This model will contain the expense informations for all 
                            entries
    """
    payment_choices = (('CASH','CASH'),('ONLINE','ONLINE'))
    expense_date = models.DateField(auto_now=False, auto_now_add=False)
    expense_type = models.CharField(max_length=100)
    lender_name = models.CharField(max_length=50,default="Manish Traders")
    borrower_name = models.CharField(max_length=100, blank=True, default="")
    payment_choices_type = models.CharField(max_length=100,choices=payment_choices,default='CASH')
    expense_amount = models.DecimalField(max_digits=12, decimal_places=2)
    created_on = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='expenses')
    last_updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='expenses_updated')
    last_updated_on = models.DateTimeField(auto_now=True)

    class Meta:
         verbose_name = "Expense"