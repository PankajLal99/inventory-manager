export interface TriggerNode {
  key: string;
  label: string;
  action: 'create' | 'edit' | 'delete' | 'status' | 'dispatch' | 'schedule';
  description: string;
  suggestedTag?: string;
}

export interface EntityGroup {
  entity: string;
  triggers: TriggerNode[];
}

export interface ModuleTree {
  module: string;
  icon: string;
  entities: EntityGroup[];
}

export const TRIGGER_TREE: ModuleTree[] = [
  {
    module: 'POS & Billing',
    icon: '🧾',
    entities: [
      {
        entity: 'POS Invoices',
        triggers: [
          { key: 'pos_invoice_create', label: 'POS Invoice Created / Saved', action: 'create', description: 'When a new POS invoice is saved', suggestedTag: 'credit_invoice' },
          { key: 'pos_cash', label: 'POS Cash Invoice', action: 'create', description: 'When a POS Cash invoice is created or checked out', suggestedTag: 'credit_invoice' },
          { key: 'pos_upi', label: 'POS UPI Invoice', action: 'create', description: 'When a POS UPI invoice is created or checked out', suggestedTag: 'credit_invoice' },
          { key: 'pos_mixed', label: 'POS Mixed (Cash + UPI) Invoice', action: 'create', description: 'When a POS Mixed invoice is created or checked out', suggestedTag: 'credit_invoice' },
          { key: 'pos_credit', label: 'POS Marked Credit', action: 'status', description: 'When a POS invoice is marked as Credit', suggestedTag: 'credit_invoice' },
          { key: 'pos_pending', label: 'POS Marked Pending', action: 'status', description: 'When a POS invoice is saved as Pending', suggestedTag: 'mt_group' },
          { key: 'pos_invoice_edit', label: 'POS Invoice Edited', action: 'edit', description: 'When an existing POS invoice is updated', suggestedTag: 'credit_invoice' },
          { key: 'pos_invoice_delete', label: 'POS Invoice Deleted', action: 'delete', description: 'When a POS invoice is deleted/voided', suggestedTag: 'mt_group' },
        ],
      },
      {
        entity: 'Replacement & Returns',
        triggers: [
          { key: 'replacement_pos', label: 'Replacement POS Created', action: 'create', description: 'When a Replacement POS bill is created', suggestedTag: 'mt_group' },
          { key: 'replacement_return_to_stock', label: 'Return to Stock', action: 'status', description: 'When replaced items are returned to stock', suggestedTag: 'mt_group' },
        ],
      },
      {
        entity: 'Repair & Service',
        triggers: [
          { key: 'repair_register', label: 'Repair Registered', action: 'create', description: 'When a new repair job is registered', suggestedTag: 'credit_invoice' },
          { key: 'repair_credit', label: 'Repair Marked Credit', action: 'status', description: 'When a repair invoice is marked Credit', suggestedTag: 'credit_invoice' },
          { key: 'repair_status_update', label: 'Repair Status Updated', action: 'edit', description: 'When repair status changes (repaired/not repaired)', suggestedTag: 'credit_invoice' },
          { key: 'repair_delivery', label: 'Repair Delivered', action: 'status', description: 'When a repair job is delivered to customer', suggestedTag: 'credit_invoice' },
        ],
      },
    ],
  },
  {
    module: 'Credit, Payments & Ledgers',
    icon: '📒',
    entities: [
      {
        entity: 'Credit Invoices',
        triggers: [
          { key: 'credit_invoice_created', label: 'Credit Invoice Saved / Photo', action: 'create', description: 'When a Credit Invoice is created or PNG uploaded', suggestedTag: 'credit_invoice' },
          { key: 'credit_invoice_edit', label: 'Credit Invoice Edited', action: 'edit', description: 'When a Credit Invoice is edited', suggestedTag: 'credit_invoice' },
          { key: 'credit_invoice_delete', label: 'Credit Invoice Deleted', action: 'delete', description: 'When a Credit Invoice is deleted', suggestedTag: 'mt_group' },
        ],
      },
      {
        entity: 'Credit Ledger & Payments',
        triggers: [
          { key: 'credit_ledger_statement', label: 'Credit Ledger Statement Sent', action: 'dispatch', description: 'When a customer Credit Ledger PNG is sent', suggestedTag: 'ledger' },
          { key: 'payment_received', label: 'Customer Payment Saved', action: 'create', description: 'When a payment entry is recorded', suggestedTag: 'ledger' },
          { key: 'payment_send_ledger', label: 'Payment Send Ledger', action: 'dispatch', description: 'When Send to Bills Group is clicked in Payments', suggestedTag: 'ledger' },
          { key: 'payment_reminder', label: 'Payment Reminder Dispatched', action: 'dispatch', description: 'When a due/overdue payment reminder is sent', suggestedTag: 'payment_reminder' },
        ],
      },
      {
        entity: 'Internal Ledger (MT Shop)',
        triggers: [
          { key: 'internal_ledger_debit', label: 'Internal Ledger Debit Saved', action: 'create', description: 'When a debit is added in Internal Ledger', suggestedTag: 'salary' },
          { key: 'internal_ledger_credit', label: 'Internal Ledger Credit Saved', action: 'create', description: 'When a credit/settlement is added in Internal Ledger', suggestedTag: 'salary' },
          { key: 'internal_ledger_cash_upi', label: 'Staff Cash / UPI / Mix Entry', action: 'create', description: 'When Cash/UPI/Mix entry is saved in Internal Ledger', suggestedTag: 'salary' },
          { key: 'internal_ledger_edit', label: 'Internal Ledger Entry Edited', action: 'edit', description: 'When an Internal Ledger entry is edited', suggestedTag: 'salary' },
          { key: 'internal_ledger_delete', label: 'Internal Ledger Entry Deleted', action: 'delete', description: 'When an Internal Ledger entry is deleted', suggestedTag: 'salary' },
        ],
      },
      {
        entity: 'Personal Ledger',
        triggers: [
          { key: 'personal_ledger_create', label: 'Personal Ledger Entry Saved', action: 'create', description: 'When a Personal Ledger entry is created', suggestedTag: 'general' },
          { key: 'personal_ledger_edit', label: 'Personal Ledger Entry Edited', action: 'edit', description: 'When a Personal Ledger entry is edited', suggestedTag: 'general' },
          { key: 'personal_ledger_delete', label: 'Personal Ledger Entry Deleted', action: 'delete', description: 'When a Personal Ledger entry is deleted', suggestedTag: 'general' },
        ],
      },
    ],
  },
  {
    module: 'Customers & Suppliers',
    icon: '👥',
    entities: [
      {
        entity: 'Customers',
        triggers: [
          { key: 'customer_create', label: 'Customer Saved / Created', action: 'create', description: 'When a new customer is created', suggestedTag: 'general' },
          { key: 'customer_edit', label: 'Customer Edited', action: 'edit', description: 'When a customer profile is updated', suggestedTag: 'general' },
          { key: 'customer_delete', label: 'Customer Deleted', action: 'delete', description: 'When a customer is deleted', suggestedTag: 'mt_group' },
          { key: 'customer_waba_link', label: 'Customer WhatsApp Group Linked', action: 'edit', description: 'When a WhatsApp group is linked to a customer', suggestedTag: 'general' },
        ],
      },
      {
        entity: 'Suppliers / Vendors',
        triggers: [
          { key: 'supplier_create', label: 'Supplier Created', action: 'create', description: 'When a new supplier is added', suggestedTag: 'general' },
          { key: 'supplier_edit', label: 'Supplier Edited', action: 'edit', description: 'When a supplier is updated', suggestedTag: 'general' },
          { key: 'supplier_delete', label: 'Supplier Deleted', action: 'delete', description: 'When a supplier is deleted', suggestedTag: 'general' },
        ],
      },
    ],
  },
  {
    module: 'Products, Catalog & Inventory',
    icon: '📦',
    entities: [
      {
        entity: 'Products',
        triggers: [
          { key: 'product_create', label: 'Product Saved / Created', action: 'create', description: 'When a new product is added', suggestedTag: 'stock_update' },
          { key: 'product_edit', label: 'Product Edited', action: 'edit', description: 'When product details or prices are updated', suggestedTag: 'stock_update' },
          { key: 'product_delete', label: 'Product Deleted', action: 'delete', description: 'When a product is deleted', suggestedTag: 'mt_group' },
          { key: 'product_stock_low', label: 'Low Stock Alert', action: 'status', description: 'When product stock drops below threshold', suggestedTag: 'stock_update' },
        ],
      },
      {
        entity: 'Purchases',
        triggers: [
          { key: 'purchase_create', label: 'Purchase Saved / Created', action: 'create', description: 'When a new purchase entry is saved', suggestedTag: 'mt_group' },
          { key: 'purchase_edit', label: 'Purchase Edited', action: 'edit', description: 'When a purchase entry is edited', suggestedTag: 'mt_group' },
          { key: 'purchase_delete', label: 'Purchase Deleted', action: 'delete', description: 'When a purchase entry is deleted', suggestedTag: 'mt_group' },
          { key: 'vendor_purchase_create', label: 'Vendor Purchase Saved', action: 'create', description: 'When a vendor purchase is recorded', suggestedTag: 'mt_group' },
          { key: 'vendor_purchase_edit', label: 'Vendor Purchase Edited', action: 'edit', description: 'When a vendor purchase is edited', suggestedTag: 'mt_group' },
          { key: 'vendor_purchase_delete', label: 'Vendor Purchase Deleted', action: 'delete', description: 'When a vendor purchase is deleted', suggestedTag: 'mt_group' },
        ],
      },
      {
        entity: 'Catalog, Stock & Pricing',
        triggers: [
          { key: 'category_create', label: 'Category Created', action: 'create', description: 'When a catalog category is added', suggestedTag: 'stock_update' },
          { key: 'brand_create', label: 'Brand Created', action: 'create', description: 'When a catalog brand is added', suggestedTag: 'stock_update' },
          { key: 'stock_adjustment', label: 'Stock Adjusted', action: 'edit', description: 'When manual stock adjustment is saved', suggestedTag: 'stock_update' },
          { key: 'defective_move_out', label: 'Defective Move-Out', action: 'status', description: 'When defective items are moved out', suggestedTag: 'mt_group' },
          { key: 'pricing_update', label: 'Pricing Updated', action: 'edit', description: 'When product pricing rules are updated', suggestedTag: 'stock_update' },
          { key: 'morning_stock_broadcast', label: '10:00 AM Stock Broadcast', action: 'schedule', description: 'Daily morning category & brand stock update', suggestedTag: 'stock_update' },
        ],
      },
    ],
  },
  {
    module: 'Salary Book & Attendance',
    icon: '💼',
    entities: [
      {
        entity: 'Employees',
        triggers: [
          { key: 'employee_create', label: 'Employee Created', action: 'create', description: 'When a new employee is added to Salary Book', suggestedTag: 'salary' },
          { key: 'employee_edit', label: 'Employee Edited', action: 'edit', description: 'When employee pay/shift/details are updated', suggestedTag: 'salary' },
          { key: 'employee_delete', label: 'Employee Deleted', action: 'delete', description: 'When an employee is deleted from Salary Book', suggestedTag: 'salary' },
        ],
      },
      {
        entity: 'Attendance & Leaves',
        triggers: [
          { key: 'attendance_checkin_out', label: 'Biometric Check-In / Out', action: 'dispatch', description: 'When an MT employee punches in/out on biometric', suggestedTag: 'attendance_checkin' },
          { key: 'attendance_manual_mark', label: 'Manual Attendance Marked', action: 'edit', description: 'When attendance is manually marked/edited', suggestedTag: 'attendance_checkin' },
          { key: 'leave_create', label: 'Leave Recorded', action: 'create', description: 'When employee leave is added', suggestedTag: 'attendance_checkin' },
          { key: 'leave_void', label: 'Leave Voided', action: 'delete', description: 'When employee leave is voided', suggestedTag: 'attendance_checkin' },
        ],
      },
      {
        entity: 'Advances & Payroll',
        triggers: [
          { key: 'salary_advance_create', label: 'Salary Advance Saved', action: 'create', description: 'When a salary advance is recorded', suggestedTag: 'salary' },
          { key: 'salary_advance_void', label: 'Salary Advance Voided', action: 'delete', description: 'When a salary advance is voided', suggestedTag: 'salary' },
          { key: 'salary_record_finalize', label: 'Salary Finalized', action: 'status', description: 'When monthly salary is finalized', suggestedTag: 'salary' },
          { key: 'salary_payment_create', label: 'Salary Payment Recorded', action: 'create', description: 'When salary payout is saved', suggestedTag: 'salary' },
        ],
      },
    ],
  },
  {
    module: 'Nightly & Scheduled Jobs',
    icon: '⏰',
    entities: [
      {
        entity: 'Automated Schedules',
        triggers: [
          { key: 'nightly_auto_pending', label: '11:45 PM Auto-Pending', action: 'schedule', description: 'Nightly unattended Pending bills (Qty Only)', suggestedTag: 'mt_group' },
          { key: 'nightly_auto_ledger', label: '11:45 PM Auto-Ledger', action: 'schedule', description: 'Nightly unattended Credit Ledger statements', suggestedTag: 'ledger' },
        ],
      },
    ],
  },
];

export const ALL_TRIGGERS: TriggerNode[] = TRIGGER_TREE.flatMap((m) =>
  m.entities.flatMap((e) => e.triggers),
);
