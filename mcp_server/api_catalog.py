"""Complete catalog of Inventory Manager /api/v1/ endpoints for MCP & Code Mode."""

from __future__ import annotations

from typing import TypedDict


class APIEndpoint(TypedDict):
    name: str
    tool_name: str
    route: str
    methods: list[str]
    module: str
    path_params: list[str]
    doc: str


API_CATALOG: list[APIEndpoint] = [
  {
    "name": "register",
    "route": "/auth/register/",
    "methods": [
      "POST"
    ],
    "module": "core",
    "path_params": [],
    "doc": "User registration endpoint",
    "tool_name": "api_register"
  },
  {
    "name": "token_obtain_pair",
    "route": "/auth/login/",
    "methods": [
      "POST"
    ],
    "module": "core",
    "path_params": [],
    "doc": "",
    "tool_name": "api_token_obtain_pair"
  },
  {
    "name": "token_refresh",
    "route": "/auth/refresh/",
    "methods": [
      "POST"
    ],
    "module": "core",
    "path_params": [],
    "doc": "Custom token refresh view that handles deleted users gracefully",
    "tool_name": "api_token_refresh"
  },
  {
    "name": "user-me",
    "route": "/auth/me/",
    "methods": [
      "GET"
    ],
    "module": "core",
    "path_params": [],
    "doc": "Get current user with groups and permissions",
    "tool_name": "api_user_me"
  },
  {
    "name": "user-list-create",
    "route": "/users/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "core",
    "path_params": [],
    "doc": "List all users or create a new user",
    "tool_name": "api_user_list_create"
  },
  {
    "name": "user-detail",
    "route": "/users/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "core",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a user",
    "tool_name": "api_user_detail"
  },
  {
    "name": "setting-list-create",
    "route": "/settings/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "core",
    "path_params": [],
    "doc": "List all settings or create a new setting",
    "tool_name": "api_setting_list_create"
  },
  {
    "name": "setting-detail",
    "route": "/settings/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "core",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a setting",
    "tool_name": "api_setting_detail"
  },
  {
    "name": "document-theme",
    "route": "/document-theme/",
    "methods": [
      "GET",
      "PUT"
    ],
    "module": "core",
    "path_params": [],
    "doc": "Shop-wide credit document theme (invoice / ledger colors + invoice typography).",
    "tool_name": "api_document_theme"
  },
  {
    "name": "ledger-export-settings",
    "route": "/ledger-export-settings/",
    "methods": [
      "GET",
      "PUT"
    ],
    "module": "core",
    "path_params": [],
    "doc": "Shop-wide credit ledger copy/PDF page-split settings (JSON on core.Setting).",
    "tool_name": "api_ledger_export_settings"
  },
  {
    "name": "invoice-export-settings",
    "route": "/invoice-export-settings/",
    "methods": [
      "GET",
      "PUT"
    ],
    "module": "core",
    "path_params": [],
    "doc": "Shop-wide invoice photo copy page-split settings (JSON on core.Setting).",
    "tool_name": "api_invoice_export_settings"
  },
  {
    "name": "product-name-color-rules",
    "route": "/product-name-color-rules/",
    "methods": [
      "GET",
      "PUT"
    ],
    "module": "core",
    "path_params": [],
    "doc": "Shop-wide custom product-name keyword color rules (JSON array on core.Setting).",
    "tool_name": "api_product_name_color_rules"
  },
  {
    "name": "emergency-mask-status",
    "route": "/emergency-mask/",
    "methods": [
      "GET"
    ],
    "module": "core",
    "path_params": [],
    "doc": "Current emergency mask status. Percent only for Admin group.",
    "tool_name": "api_emergency_mask_status"
  },
  {
    "name": "emergency-mask-activate",
    "route": "/emergency-mask/activate/",
    "methods": [
      "POST"
    ],
    "module": "core",
    "path_params": [],
    "doc": "One-way activate emergency display mask (any authenticated user).",
    "tool_name": "api_emergency_mask_activate"
  },
  {
    "name": "custom-nav-links-mine",
    "route": "/custom-nav-links/mine/",
    "methods": [
      "GET"
    ],
    "module": "core",
    "path_params": [],
    "doc": "Links visible to the current user (assigned by user id or group).",
    "tool_name": "api_custom_nav_links_mine"
  },
  {
    "name": "custom-nav-links-options",
    "route": "/custom-nav-links/options/",
    "methods": [
      "GET"
    ],
    "module": "core",
    "path_params": [],
    "doc": "Admin: users and groups for assignment multi-selects.",
    "tool_name": "api_custom_nav_links_options"
  },
  {
    "name": "custom-nav-links-list-create",
    "route": "/custom-nav-links/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "core",
    "path_params": [],
    "doc": "Admin: list all custom nav links or create one.",
    "tool_name": "api_custom_nav_links_list_create"
  },
  {
    "name": "custom-nav-links-detail",
    "route": "/custom-nav-links/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "core",
    "path_params": [
      "pk"
    ],
    "doc": "Admin: retrieve, update, or delete a custom nav link.",
    "tool_name": "api_custom_nav_links_detail"
  },
  {
    "name": "audit-log-list",
    "route": "/audit-logs/",
    "methods": [
      "GET"
    ],
    "module": "core",
    "path_params": [],
    "doc": "List all audit logs with filtering",
    "tool_name": "api_audit_log_list"
  },
  {
    "name": "audit-log-detail",
    "route": "/audit-logs/<int:pk>/",
    "methods": [
      "GET"
    ],
    "module": "core",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve an audit log",
    "tool_name": "api_audit_log_detail"
  },
  {
    "name": "global-search",
    "route": "/search/",
    "methods": [
      "GET"
    ],
    "module": "core",
    "path_params": [],
    "doc": "Global search across all entities. Optional product_limit (default 40); 0 or 'all' = cap at 500.",
    "tool_name": "api_global_search"
  },
  {
    "name": "store-list-create",
    "route": "/stores/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "locations",
    "path_params": [],
    "doc": "List all stores or create a new store (create requires admin)",
    "tool_name": "api_store_list_create"
  },
  {
    "name": "store-detail",
    "route": "/stores/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "locations",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a store (update/delete requires admin)",
    "tool_name": "api_store_detail"
  },
  {
    "name": "warehouse-list-create",
    "route": "/warehouses/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "locations",
    "path_params": [],
    "doc": "List all warehouses or create a new warehouse",
    "tool_name": "api_warehouse_list_create"
  },
  {
    "name": "warehouse-detail",
    "route": "/warehouses/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "locations",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a warehouse",
    "tool_name": "api_warehouse_detail"
  },
  {
    "name": "category-list-create",
    "route": "/categories/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "List all categories or create a new category",
    "tool_name": "api_category_list_create"
  },
  {
    "name": "category-detail",
    "route": "/categories/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a category",
    "tool_name": "api_category_detail"
  },
  {
    "name": "brand-list-create",
    "route": "/brands/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "List all brands or create a new brand",
    "tool_name": "api_brand_list_create"
  },
  {
    "name": "brand-detail",
    "route": "/brands/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a brand",
    "tool_name": "api_brand_detail"
  },
  {
    "name": "tax-rate-list-create",
    "route": "/tax-rates/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "List all tax rates or create a new tax rate",
    "tool_name": "api_tax_rate_list_create"
  },
  {
    "name": "tax-rate-detail",
    "route": "/tax-rates/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a tax rate",
    "tool_name": "api_tax_rate_detail"
  },
  {
    "name": "product-list-create",
    "route": "/products/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "",
    "tool_name": "api_product_list_create"
  },
  {
    "name": "product-detail",
    "route": "/products/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a product",
    "tool_name": "api_product_detail"
  },
  {
    "name": "product-variants",
    "route": "/products/<int:pk>/variants/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Get or create variants for a product",
    "tool_name": "api_product_variants"
  },
  {
    "name": "product-barcodes",
    "route": "/products/<int:pk>/barcodes/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Get or create barcodes for a product",
    "tool_name": "api_product_barcodes"
  },
  {
    "name": "product-barcodes-full",
    "route": "/products/<int:pk>/barcodes-full/",
    "methods": [
      "GET"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Get all barcodes for a product, grouped by tag, with location. For product detail page only.",
    "tool_name": "api_product_barcodes_full"
  },
  {
    "name": "product-invoices",
    "route": "/products/<int:pk>/invoices/",
    "methods": [
      "GET"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Get invoices that contain this product. For product detail page only.",
    "tool_name": "api_product_invoices"
  },
  {
    "name": "product-components",
    "route": "/products/<int:pk>/components/",
    "methods": [
      "GET",
      "PUT"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Get or update components for a product",
    "tool_name": "api_product_components"
  },
  {
    "name": "product-backfill-barcodes",
    "route": "/products/backfill-barcodes/",
    "methods": [
      "POST"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "Backfill barcodes for products that don't have them",
    "tool_name": "api_product_backfill_barcodes"
  },
  {
    "name": "product-generate-label",
    "route": "/products/generate-label/",
    "methods": [
      "POST"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "Generate label locally (legacy endpoint - accepts ZPL code for compatibility)",
    "tool_name": "api_product_generate_label"
  },
  {
    "name": "product-generate-labels",
    "route": "/products/<int:pk>/generate-labels/",
    "methods": [
      "POST"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Batch generate labels for all barcodes of a product - OPTIMIZED for shared hosting",
    "tool_name": "api_product_generate_labels"
  },
  {
    "name": "product-get-labels",
    "route": "/products/<int:pk>/labels/",
    "methods": [
      "GET"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Get existing labels for a product (without generating new ones)",
    "tool_name": "api_product_get_labels"
  },
  {
    "name": "product-labels-status",
    "route": "/products/<int:pk>/labels-status/",
    "methods": [
      "GET"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Check if labels are already generated for a product",
    "tool_name": "api_product_labels_status"
  },
  {
    "name": "product-regenerate-labels",
    "route": "/products/<int:pk>/regenerate-labels/",
    "methods": [
      "POST"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Regenerate labels for a product via Azure API",
    "tool_name": "api_product_regenerate_labels"
  },
  {
    "name": "variant-list-create",
    "route": "/variants/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "List all product variants or create a new variant",
    "tool_name": "api_variant_list_create"
  },
  {
    "name": "variant-detail",
    "route": "/variants/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a product variant",
    "tool_name": "api_variant_detail"
  },
  {
    "name": "barcode-list-create",
    "route": "/barcodes/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "List all barcodes or create a new barcode",
    "tool_name": "api_barcode_list_create"
  },
  {
    "name": "barcode-detail",
    "route": "/barcodes/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a barcode",
    "tool_name": "api_barcode_detail"
  },
  {
    "name": "barcode-by-barcode-query",
    "route": "/barcodes/by-barcode/",
    "methods": [
      "GET"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "Look up product by barcode/SKU",
    "tool_name": "api_barcode_by_barcode_query"
  },
  {
    "name": "barcode-by-barcode",
    "route": "/barcodes/by-barcode/<path:barcode>/",
    "methods": [
      "GET"
    ],
    "module": "catalog",
    "path_params": [
      "barcode"
    ],
    "doc": "Look up product by barcode/SKU",
    "tool_name": "api_barcode_by_barcode"
  },
  {
    "name": "update-barcode-tag",
    "route": "/barcodes/<int:barcode_id>/update-tag/",
    "methods": [
      "PUT",
      "PATCH"
    ],
    "module": "catalog",
    "path_params": [
      "barcode_id"
    ],
    "doc": "Update barcode tag with validation for allowed transitions",
    "tool_name": "api_update_barcode_tag"
  },
  {
    "name": "bulk-update-barcode-tags",
    "route": "/barcodes/bulk-update-tags/",
    "methods": [
      "POST"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "Bulk update barcode tags with validation and invoice updates",
    "tool_name": "api_bulk_update_barcode_tags"
  },
  {
    "name": "data-validation-check",
    "route": "/data-validation/check/",
    "methods": [
      "GET"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "Run comprehensive data validation checks",
    "tool_name": "api_data_validation_check"
  },
  {
    "name": "defective-product-move-out",
    "route": "/defective-products/move-out/",
    "methods": [
      "POST"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "Create defective product move-out transactions, one invoice per supplier.",
    "tool_name": "api_defective_product_move_out"
  },
  {
    "name": "defective-product-move-out-list",
    "route": "/defective-products/move-outs/",
    "methods": [
      "GET"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "List all defective product move-outs",
    "tool_name": "api_defective_product_move_out_list"
  },
  {
    "name": "defective-selectable-barcodes",
    "route": "/defective-products/selectable-barcodes/",
    "methods": [
      "GET"
    ],
    "module": "catalog",
    "path_params": [],
    "doc": "Compact defective barcodes for products already shown on the Products page.",
    "tool_name": "api_defective_selectable_barcodes"
  },
  {
    "name": "defective-product-move-out-detail",
    "route": "/defective-products/move-outs/<int:pk>/",
    "methods": [
      "GET",
      "PATCH",
      "DELETE"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Get details of a specific move-out, update total_adjustment, or delete it.",
    "tool_name": "api_defective_product_move_out_detail"
  },
  {
    "name": "defective-product-move-out-add-items",
    "route": "/defective-products/move-outs/<int:pk>/add-items/",
    "methods": [
      "POST"
    ],
    "module": "catalog",
    "path_params": [
      "pk"
    ],
    "doc": "Add barcode items to an existing defective move-out.",
    "tool_name": "api_defective_product_move_out_add_items"
  },
  {
    "name": "stock-fast-list",
    "route": "/stock/fast/",
    "methods": [
      "GET"
    ],
    "module": "inventory",
    "path_params": [],
    "doc": "Ultra-fast SQL-view stock summary (supports search, category, brand, status, summary_only, compact=true, limit up to 500)",
    "tool_name": "api_stock_fast_list"
  },
  {
    "name": "stock-fast-detail",
    "route": "/stock/fast/<int:product_id>/",
    "methods": [
      "GET"
    ],
    "module": "inventory",
    "path_params": [
      "product_id"
    ],
    "doc": "Ultra-fast single-product SQL-view stock summary with supplier breakdown",
    "tool_name": "api_stock_fast_detail"
  },
  {
    "name": "stock-list",
    "route": "/stock/",
    "methods": [
      "GET"
    ],
    "module": "inventory",
    "path_params": [],
    "doc": "Legacy stock list (slow for large queries; prefer check_product_stock or stock-fast-list)",
    "tool_name": "api_stock_list"
  },
  {
    "name": "stock-detail",
    "route": "/stock/<int:pk>/",
    "methods": [
      "GET"
    ],
    "module": "inventory",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve a stock entry",
    "tool_name": "api_stock_detail"
  },
  {
    "name": "stock-low",
    "route": "/stock/low/",
    "methods": [
      "GET"
    ],
    "module": "inventory",
    "path_params": [],
    "doc": "Optimized low stock query with caching",
    "tool_name": "api_stock_low"
  },
  {
    "name": "stock-out-of-stock",
    "route": "/stock/out-of-stock/",
    "methods": [
      "GET"
    ],
    "module": "inventory",
    "path_params": [],
    "doc": "Optimized out of stock query with caching",
    "tool_name": "api_stock_out_of_stock"
  },
  {
    "name": "stock-batch-list",
    "route": "/stock/batches/",
    "methods": [
      "GET"
    ],
    "module": "inventory",
    "path_params": [],
    "doc": "List all stock batches",
    "tool_name": "api_stock_batch_list"
  },
  {
    "name": "stock-batch-detail",
    "route": "/stock/batches/<int:pk>/",
    "methods": [
      "GET"
    ],
    "module": "inventory",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve a stock batch",
    "tool_name": "api_stock_batch_detail"
  },
  {
    "name": "stock-adjustment-list-create",
    "route": "/stock-adjustments/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "inventory",
    "path_params": [],
    "doc": "List all stock adjustments or create a new adjustment",
    "tool_name": "api_stock_adjustment_list_create"
  },
  {
    "name": "stock-adjustment-detail",
    "route": "/stock-adjustments/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "inventory",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a stock adjustment",
    "tool_name": "api_stock_adjustment_detail"
  },
  {
    "name": "stock-transfer-list-create",
    "route": "/stock-transfers/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "inventory",
    "path_params": [],
    "doc": "List all stock transfers or create a new transfer",
    "tool_name": "api_stock_transfer_list_create"
  },
  {
    "name": "stock-transfer-detail",
    "route": "/stock-transfers/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "inventory",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a stock transfer",
    "tool_name": "api_stock_transfer_detail"
  },
  {
    "name": "customer-group-list-create",
    "route": "/customer-groups/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "List all customer groups or create a new group",
    "tool_name": "api_customer_group_list_create"
  },
  {
    "name": "customer-group-detail",
    "route": "/customer-groups/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "parties",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a customer group",
    "tool_name": "api_customer_group_detail"
  },
  {
    "name": "customer-list-create",
    "route": "/customers/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "List all customers or create a new customer",
    "tool_name": "api_customer_list_create"
  },
  {
    "name": "customer-detail",
    "route": "/customers/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "parties",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a customer",
    "tool_name": "api_customer_detail"
  },
  {
    "name": "customer-balance",
    "route": "/customers/<int:pk>/balance/",
    "methods": [
      "GET"
    ],
    "module": "parties",
    "path_params": [
      "pk"
    ],
    "doc": "Get customer credit balance",
    "tool_name": "api_customer_balance"
  },
  {
    "name": "customer-adjust-credit",
    "route": "/customers/<int:pk>/adjust-credit/",
    "methods": [
      "POST"
    ],
    "module": "parties",
    "path_params": [
      "pk"
    ],
    "doc": "Adjust customer credit balance",
    "tool_name": "api_customer_adjust_credit"
  },
  {
    "name": "payment-reminder-list-create",
    "route": "/payment-reminders/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "List payment reminders or create a new reminder.",
    "tool_name": "api_payment_reminder_list_create"
  },
  {
    "name": "payment-reminder-detail",
    "route": "/payment-reminders/<int:reminder_id>/",
    "methods": [
      "GET",
      "PATCH",
      "DELETE"
    ],
    "module": "parties",
    "path_params": [
      "reminder_id"
    ],
    "doc": "Retrieve, update, or delete a payment reminder.",
    "tool_name": "api_payment_reminder_detail"
  },
  {
    "name": "payment-reminder-calendar",
    "route": "/payment-reminders/calendar/",
    "methods": [
      "GET"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "Calendar data for payment reminders with customer/date/group filters.",
    "tool_name": "api_payment_reminder_calendar"
  },
  {
    "name": "supplier-list-create",
    "route": "/suppliers/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "List all suppliers or create a new supplier",
    "tool_name": "api_supplier_list_create"
  },
  {
    "name": "supplier-detail",
    "route": "/suppliers/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "parties",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a supplier",
    "tool_name": "api_supplier_detail"
  },
  {
    "name": "ledger-entry-list-create",
    "route": "/ledger/entries/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "List ledger entries; non-admin create is limited to manual payments.",
    "tool_name": "api_ledger_entry_list_create"
  },
  {
    "name": "ledger-entry-retrieve-update-destroy",
    "route": "/ledger/entries/<int:entry_id>/",
    "methods": [
      "GET",
      "PATCH",
      "DELETE"
    ],
    "module": "parties",
    "path_params": [
      "entry_id"
    ],
    "doc": "Retrieve, update or delete a ledger entry.",
    "tool_name": "api_ledger_entry_retrieve_update_destroy"
  },
  {
    "name": "ledger-summary",
    "route": "/ledger/summary/",
    "methods": [
      "GET"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "Get ledger summary: Total Credit, Total Debit, Number of Accounts (Admin only)",
    "tool_name": "api_ledger_summary"
  },
  {
    "name": "ledger-by-customer",
    "route": "/ledger/by-customer/",
    "methods": [
      "GET"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "Get ledger entries aggregated by customer (Admin only). Returns one row per customer with totals.",
    "tool_name": "api_ledger_by_customer"
  },
  {
    "name": "ledger-customer-detail",
    "route": "/ledger/customers/<int:customer_id>/",
    "methods": [
      "GET"
    ],
    "module": "parties",
    "path_params": [
      "customer_id"
    ],
    "doc": "Get ledger entries for a specific customer with running balance (Admin only).",
    "tool_name": "api_ledger_customer_detail"
  },
  {
    "name": "ledger-customer-invoice-items-by-category",
    "route": "/ledger/customers/<int:customer_id>/invoice-items-by-category/",
    "methods": [
      "GET"
    ],
    "module": "parties",
    "path_params": [
      "customer_id"
    ],
    "doc": "Get count of invoice items (products sold) by category for a ledger customer (Admin only).",
    "tool_name": "api_ledger_customer_invoice_items_by_category"
  },
  {
    "name": "personal-customer-list-create",
    "route": "/personal-customers/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "List all personal customers or create a new personal customer",
    "tool_name": "api_personal_customer_list_create"
  },
  {
    "name": "personal-customer-detail",
    "route": "/personal-customers/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "parties",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a personal customer",
    "tool_name": "api_personal_customer_detail"
  },
  {
    "name": "personal-ledger-entry-list-create",
    "route": "/personal-ledger/entries/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "List all personal ledger entries or create a new entry (Admin / Admin2)",
    "tool_name": "api_personal_ledger_entry_list_create"
  },
  {
    "name": "personal-ledger-entry-retrieve-update-destroy",
    "route": "/personal-ledger/entries/<int:entry_id>/",
    "methods": [
      "GET",
      "PATCH",
      "DELETE"
    ],
    "module": "parties",
    "path_params": [
      "entry_id"
    ],
    "doc": "Retrieve, update or delete a personal ledger entry (Admin / Admin2).",
    "tool_name": "api_personal_ledger_entry_retrieve_update_destroy"
  },
  {
    "name": "personal-ledger-summary",
    "route": "/personal-ledger/summary/",
    "methods": [
      "GET"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "Get personal ledger summary: Total Credit, Total Debit, Number of Accounts (Admin / Admin2)",
    "tool_name": "api_personal_ledger_summary"
  },
  {
    "name": "personal-ledger-customer-detail",
    "route": "/personal-ledger/customers/<int:customer_id>/",
    "methods": [
      "GET"
    ],
    "module": "parties",
    "path_params": [
      "customer_id"
    ],
    "doc": "Get personal ledger entries for a specific customer with running balance (Admin / Admin2).",
    "tool_name": "api_personal_ledger_customer_detail"
  },
  {
    "name": "internal-customer-list-create",
    "route": "/internal-customers/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "List Customers in MTSHOP group or create one (Admin only). Uses Customer model only.",
    "tool_name": "api_internal_customer_list_create"
  },
  {
    "name": "internal-customer-detail",
    "route": "/internal-customers/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "parties",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a Customer in MTSHOP group (Admin only). Uses Customer model only.",
    "tool_name": "api_internal_customer_detail"
  },
  {
    "name": "internal-ledger-entry-list-create",
    "route": "/internal-ledger/entries/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "List internal ledger entries for MTSHOP customers only, or create a new entry (Admin only).",
    "tool_name": "api_internal_ledger_entry_list_create"
  },
  {
    "name": "internal-ledger-entry-retrieve-update-destroy",
    "route": "/internal-ledger/entries/<int:entry_id>/",
    "methods": [
      "GET",
      "PATCH",
      "DELETE"
    ],
    "module": "parties",
    "path_params": [
      "entry_id"
    ],
    "doc": "Retrieve, update or delete an internal ledger entry for MTSHOP customers only (Admin only).",
    "tool_name": "api_internal_ledger_entry_retrieve_update_destroy"
  },
  {
    "name": "internal-ledger-summary",
    "route": "/internal-ledger/summary/",
    "methods": [
      "GET"
    ],
    "module": "parties",
    "path_params": [],
    "doc": "Get internal ledger summary for customers in MTSHOP group (Admin only).",
    "tool_name": "api_internal_ledger_summary"
  },
  {
    "name": "internal-ledger-customer-detail",
    "route": "/internal-ledger/customers/<int:customer_id>/",
    "methods": [
      "GET"
    ],
    "module": "parties",
    "path_params": [
      "customer_id"
    ],
    "doc": "Get internal ledger entries for a specific MTSHOP customer with running balance (Admin only).",
    "tool_name": "api_internal_ledger_customer_detail"
  },
  {
    "name": "purchase-list-create",
    "route": "/purchases/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "purchasing",
    "path_params": [],
    "doc": "List all purchases or create a new purchase",
    "tool_name": "api_purchase_list_create"
  },
  {
    "name": "purchase-detail",
    "route": "/purchases/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "purchasing",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a purchase",
    "tool_name": "api_purchase_detail"
  },
  {
    "name": "purchase-items",
    "route": "/purchases/<int:pk>/items/",
    "methods": [
      "GET",
      "POST",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "purchasing",
    "path_params": [
      "pk"
    ],
    "doc": "Get, create, update or delete items for a purchase",
    "tool_name": "api_purchase_items"
  },
  {
    "name": "purchase-finalize",
    "route": "/purchases/<int:pk>/finalize/",
    "methods": [
      "POST"
    ],
    "module": "purchasing",
    "path_params": [
      "pk"
    ],
    "doc": "Finalize a purchase - updates inventory and changes status to finalized",
    "tool_name": "api_purchase_finalize"
  },
  {
    "name": "purchase-redistribute-stock",
    "route": "/purchases/<int:pk>/redistribute-stock/",
    "methods": [
      "POST"
    ],
    "module": "purchasing",
    "path_params": [
      "pk"
    ],
    "doc": "Redistribute stock for a finalized purchase between shop and warehouse.",
    "tool_name": "api_purchase_redistribute_stock"
  },
  {
    "name": "purchase-generate-labels",
    "route": "/purchases/<int:pk>/generate-labels/",
    "methods": [
      "POST"
    ],
    "module": "purchasing",
    "path_params": [
      "pk"
    ],
    "doc": "Generate/queue labels for all printable barcodes on a purchase (bulk, chunked).",
    "tool_name": "api_purchase_generate_labels"
  },
  {
    "name": "purchase-item-update-printed",
    "route": "/purchases/items/<int:item_id>/update-printed/",
    "methods": [
      "PATCH"
    ],
    "module": "purchasing",
    "path_params": [
      "item_id"
    ],
    "doc": "Update the printed status of a purchase item",
    "tool_name": "api_purchase_item_update_printed"
  },
  {
    "name": "vendor-purchase-list-create",
    "route": "/vendor-purchases/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "purchasing",
    "path_params": [],
    "doc": "Public endpoint for vendors to view and create their purchases",
    "tool_name": "api_vendor_purchase_list_create"
  },
  {
    "name": "vendor-purchase-detail",
    "route": "/vendor-purchases/<int:pk>/",
    "methods": [
      "GET",
      "PATCH"
    ],
    "module": "purchasing",
    "path_params": [
      "pk"
    ],
    "doc": "Public endpoint for vendors to view and update their purchases",
    "tool_name": "api_vendor_purchase_detail"
  },
  {
    "name": "vendor-purchase-cancel",
    "route": "/vendor-purchases/<int:pk>/cancel/",
    "methods": [
      "POST"
    ],
    "module": "purchasing",
    "path_params": [
      "pk"
    ],
    "doc": "Cancel a draft purchase (vendor endpoint) - deletes non-sold barcodes, keeps product",
    "tool_name": "api_vendor_purchase_cancel"
  },
  {
    "name": "price-list-list-create",
    "route": "/price-lists/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "pricing",
    "path_params": [],
    "doc": "List all price lists or create a new price list",
    "tool_name": "api_price_list_list_create"
  },
  {
    "name": "price-list-detail",
    "route": "/price-lists/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "pricing",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a price list",
    "tool_name": "api_price_list_detail"
  },
  {
    "name": "price-list-items",
    "route": "/price-lists/<int:pk>/items/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "pricing",
    "path_params": [
      "pk"
    ],
    "doc": "Get or create items for a price list",
    "tool_name": "api_price_list_items"
  },
  {
    "name": "promotion-list-create",
    "route": "/promotions/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "pricing",
    "path_params": [],
    "doc": "List all promotions or create a new promotion",
    "tool_name": "api_promotion_list_create"
  },
  {
    "name": "promotion-detail",
    "route": "/promotions/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "pricing",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a promotion",
    "tool_name": "api_promotion_detail"
  },
  {
    "name": "promotion-validate",
    "route": "/promotions/validate/",
    "methods": [
      "POST"
    ],
    "module": "pricing",
    "path_params": [],
    "doc": "Validate promotions against cart",
    "tool_name": "api_promotion_validate"
  },
  {
    "name": "bulk-price-update-preview",
    "route": "/pricing/bulk-update/preview/",
    "methods": [
      "POST"
    ],
    "module": "pricing",
    "path_params": [],
    "doc": "Preview bulk price update",
    "tool_name": "api_bulk_price_update_preview"
  },
  {
    "name": "bulk-price-update-commit",
    "route": "/pricing/bulk-update/commit/",
    "methods": [
      "POST"
    ],
    "module": "pricing",
    "path_params": [],
    "doc": "Commit bulk price update",
    "tool_name": "api_bulk_price_update_commit"
  },
  {
    "name": "bulk-price-update-log-list",
    "route": "/pricing/change-log/",
    "methods": [
      "GET"
    ],
    "module": "pricing",
    "path_params": [],
    "doc": "List all bulk price update logs",
    "tool_name": "api_bulk_price_update_log_list"
  },
  {
    "name": "bulk-price-update-log-detail",
    "route": "/pricing/change-log/<int:pk>/",
    "methods": [
      "GET"
    ],
    "module": "pricing",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve a bulk price update log",
    "tool_name": "api_bulk_price_update_log_detail"
  },
  {
    "name": "pos-session-list-create",
    "route": "/pos/sessions/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "List all POS sessions or create a new session",
    "tool_name": "api_pos_session_list_create"
  },
  {
    "name": "pos-session-detail",
    "route": "/pos/sessions/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a POS session",
    "tool_name": "api_pos_session_detail"
  },
  {
    "name": "pos-session-close",
    "route": "/pos/sessions/<int:pk>/close/",
    "methods": [
      "PATCH"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Close a POS session",
    "tool_name": "api_pos_session_close"
  },
  {
    "name": "cart-list-create",
    "route": "/pos/carts/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "List all carts or create a new cart",
    "tool_name": "api_cart_list_create"
  },
  {
    "name": "active-carts-overview",
    "route": "/pos/carts/overview/",
    "methods": [
      "GET"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "List all active and held carts (read-only overview): which user, locked, items. Includes EDIT-* (invoice edit) carts.",
    "tool_name": "api_active_carts_overview"
  },
  {
    "name": "cart-resume-to-me",
    "route": "/pos/carts/<int:pk>/resume-to-me/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Create a new cart for the current user, move all line items from the source cart onto it,",
    "tool_name": "api_cart_resume_to_me"
  },
  {
    "name": "cart-detail",
    "route": "/pos/carts/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a cart",
    "tool_name": "api_cart_detail"
  },
  {
    "name": "cart-discard-otp",
    "route": "/pos/carts/<int:pk>/discard-otp/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Generate a 6-digit OTP and send concise cart summary + counts to owner's WhatsApp (918305486161) via IntraFlow.",
    "tool_name": "api_cart_discard_otp"
  },
  {
    "name": "cart-items",
    "route": "/pos/carts/<int:pk>/items/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Add item to cart - prevents duplicate items",
    "tool_name": "api_cart_items"
  },
  {
    "name": "cart-item-update",
    "route": "/pos/carts/<int:pk>/items/<int:item_id>/",
    "methods": [
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "pos",
    "path_params": [
      "pk",
      "item_id"
    ],
    "doc": "Update or delete a cart item",
    "tool_name": "api_cart_item_update"
  },
  {
    "name": "cart-item-remove-sku",
    "route": "/pos/carts/<int:pk>/items/<int:item_id>/remove-sku/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk",
      "item_id"
    ],
    "doc": "Remove a specific SKU/barcode from a cart item",
    "tool_name": "api_cart_item_remove_sku"
  },
  {
    "name": "cart-hold",
    "route": "/pos/carts/<int:pk>/hold/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Hold a cart",
    "tool_name": "api_cart_hold"
  },
  {
    "name": "cart-unhold",
    "route": "/pos/carts/<int:pk>/unhold/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Unhold a cart",
    "tool_name": "api_cart_unhold"
  },
  {
    "name": "cart-checkout",
    "route": "/pos/carts/<int:pk>/checkout/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Checkout a cart - create invoice and update stock with row-level locking.",
    "tool_name": "api_cart_checkout"
  },
  {
    "name": "cart-bulk-barcodes-check",
    "route": "/pos/carts/bulk-barcodes-check/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Check bulk barcodes for POS add-to-cart. Only barcodes with tag 'new' or 'returned'",
    "tool_name": "api_cart_bulk_barcodes_check"
  },
  {
    "name": "invoice-list-create",
    "route": "/pos/invoices/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "List all invoices or create a new invoice",
    "tool_name": "api_invoice_list_create"
  },
  {
    "name": "invoice-detail",
    "route": "/pos/invoices/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete an invoice",
    "tool_name": "api_invoice_detail"
  },
  {
    "name": "invoice-items",
    "route": "/pos/invoices/<int:pk>/items/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Add item to invoice",
    "tool_name": "api_invoice_items"
  },
  {
    "name": "invoice-item-detail",
    "route": "/pos/invoices/<int:pk>/items/<int:item_id>/",
    "methods": [
      "PATCH",
      "DELETE"
    ],
    "module": "pos",
    "path_params": [
      "pk",
      "item_id"
    ],
    "doc": "Update or delete invoice item",
    "tool_name": "api_invoice_item_detail"
  },
  {
    "name": "invoice-item-restore-barcode",
    "route": "/pos/invoices/<int:pk>/items/<int:item_id>/restore-barcode/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk",
      "item_id"
    ],
    "doc": "Re-link a paid invoice line to its catalog Barcode using the scanned sticker (when FK was cleared).",
    "tool_name": "api_invoice_item_restore_barcode"
  },
  {
    "name": "invoice-payments",
    "route": "/pos/invoices/<int:pk>/payments/",
    "methods": [
      "POST",
      "PATCH"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Add payment to invoice or update an existing payment.",
    "tool_name": "api_invoice_payments"
  },
  {
    "name": "invoice-void",
    "route": "/pos/invoices/<int:pk>/void/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Void an invoice",
    "tool_name": "api_invoice_void"
  },
  {
    "name": "invoice-checkout",
    "route": "/pos/invoices/<int:pk>/checkout/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Checkout a pending invoice - convert to sale/credit/pending invoice and update stock",
    "tool_name": "api_invoice_checkout"
  },
  {
    "name": "invoice-edit",
    "route": "/pos/invoices/<int:pk>/edit/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Create an edit cart from an invoice so user can modify items. All invoice types/statuses allowed except void.",
    "tool_name": "api_invoice_edit"
  },
  {
    "name": "invoice-update",
    "route": "/pos/invoices/<int:pk>/update/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Update invoice from an edit cart: replace items and recalc totals.",
    "tool_name": "api_invoice_update"
  },
  {
    "name": "invoice-mark-credit",
    "route": "/pos/invoices/<int:pk>/mark-credit/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Mark an invoice as credit and create ledger entry",
    "tool_name": "api_invoice_mark_credit"
  },
  {
    "name": "invoice-reopen-in-pos",
    "route": "/pos/invoices/<int:pk>/reopen-in-pos/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Reopen a saved invoice back into an active POS cart, preserving items, prices, customer, and scanned barcodes.",
    "tool_name": "api_invoice_reopen_in_pos"
  },
  {
    "name": "invoice-return",
    "route": "/pos/invoices/<int:pk>/return/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Create return for an invoice",
    "tool_name": "api_invoice_return"
  },
  {
    "name": "invoice-exchange",
    "route": "/pos/invoices/<int:pk>/exchange/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Create exchange for an invoice",
    "tool_name": "api_invoice_exchange"
  },
  {
    "name": "return-list-create",
    "route": "/returns/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "List all returns or create a new return",
    "tool_name": "api_return_list_create"
  },
  {
    "name": "return-detail",
    "route": "/returns/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update or delete a return",
    "tool_name": "api_return_detail"
  },
  {
    "name": "return-credit-note",
    "route": "/returns/<int:pk>/credit-note/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Create credit note for a return",
    "tool_name": "api_return_credit_note"
  },
  {
    "name": "return-refund",
    "route": "/returns/<int:pk>/refund/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Process refund for a return",
    "tool_name": "api_return_refund"
  },
  {
    "name": "expense-list-create",
    "route": "/expenses/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "List all expenses or create a new expense.",
    "tool_name": "api_expense_list_create"
  },
  {
    "name": "expense-type-suggestions",
    "route": "/expenses/types/",
    "methods": [
      "GET"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Return distinct expense types for autocomplete suggestions.",
    "tool_name": "api_expense_type_suggestions"
  },
  {
    "name": "expense-borrower-suggestions",
    "route": "/expenses/borrowers/",
    "methods": [
      "GET"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Return distinct borrower names for autocomplete suggestions.",
    "tool_name": "api_expense_borrower_suggestions"
  },
  {
    "name": "expense-detail",
    "route": "/expenses/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update, or delete an expense.",
    "tool_name": "api_expense_detail"
  },
  {
    "name": "invoice-tag-list-create",
    "route": "/invoice-tags/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "List all invoice tags or create a new tag.",
    "tool_name": "api_invoice_tag_list_create"
  },
  {
    "name": "invoice-tag-detail",
    "route": "/invoice-tags/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve, update, or soft-delete an invoice tag.",
    "tool_name": "api_invoice_tag_detail"
  },
  {
    "name": "credit-note-list",
    "route": "/credit-notes/",
    "methods": [
      "GET"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "List all credit notes",
    "tool_name": "api_credit_note_list"
  },
  {
    "name": "credit-note-detail",
    "route": "/credit-notes/<int:pk>/",
    "methods": [
      "GET"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve a credit note with nested return and items.",
    "tool_name": "api_credit_note_detail"
  },
  {
    "name": "replacement-check",
    "route": "/pos/replacement/check/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Check if a product/barcode is replaceable (was sold) - searches by SKU in invoice items",
    "tool_name": "api_replacement_check"
  },
  {
    "name": "replacement-create",
    "route": "/pos/replacement/create/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Create a replacement entry - mark barcode as UNKNOWN (don't update inventory)",
    "tool_name": "api_replacement_create"
  },
  {
    "name": "replacement-reserve-barcode",
    "route": "/pos/replacement/reserve-barcode/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Reserve/release replacement barcode by toggling tag to/from in-cart.",
    "tool_name": "api_replacement_reserve_barcode"
  },
  {
    "name": "replacement-update-tag",
    "route": "/pos/replacement/barcode/<int:barcode_id>/update-tag/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "barcode_id"
    ],
    "doc": "Update barcode tag (RETURNED/DEFECTIVE) and handle inventory accordingly",
    "tool_name": "api_replacement_update_tag"
  },
  {
    "name": "replacement-replace",
    "route": "/pos/replacement/replace/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Replace a sold item with another item - update invoice and inventory",
    "tool_name": "api_replacement_replace"
  },
  {
    "name": "replacement-return",
    "route": "/pos/replacement/return/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Return a sold item - remove from invoice and add back to inventory",
    "tool_name": "api_replacement_return"
  },
  {
    "name": "replacement-defective",
    "route": "/pos/replacement/defective/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Mark a sold item as defective - remove from invoice, don't add to inventory",
    "tool_name": "api_replacement_defective"
  },
  {
    "name": "find-invoice-by-barcode",
    "route": "/pos/replacement/find-invoice/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Find invoice by barcode/SKU or invoice number for replacement.",
    "tool_name": "api_find_invoice_by_barcode"
  },
  {
    "name": "bulk-barcodes-check",
    "route": "/pos/replacement/bulk-barcodes-check/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Check bulk barcodes for credit note: resolve each to sold invoice item, ensure single customer.",
    "tool_name": "api_bulk_barcodes_check"
  },
  {
    "name": "search-invoices-by-number",
    "route": "/pos/replacement/search-invoices/",
    "methods": [
      "GET"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Search invoices by partial invoice number - returns list of matching invoices",
    "tool_name": "api_search_invoices_by_number"
  },
  {
    "name": "process-replacement",
    "route": "/pos/replacement/<int:invoice_id>/process/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "invoice_id"
    ],
    "doc": "Process replacement - mark items as unknown and remove/reduce items from invoice",
    "tool_name": "api_process_replacement"
  },
  {
    "name": "replacement-credit-note",
    "route": "/pos/replacement/<int:invoice_id>/credit-note/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "invoice_id"
    ],
    "doc": "Process replacement with credit note - remove items from invoice, add to stock, create credit note",
    "tool_name": "api_replacement_credit_note"
  },
  {
    "name": "replacement-pos-lookup",
    "route": "/pos/replacement-pos/lookup/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "",
    "tool_name": "api_replacement_pos_lookup"
  },
  {
    "name": "replacement-pos-create",
    "route": "/pos/replacement-pos/create/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "",
    "tool_name": "api_replacement_pos_create"
  },
  {
    "name": "replacement-pos-finalize",
    "route": "/pos/replacement-pos/<int:pk>/finalize/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Finalize a pending replacement-return invoice created via Replacement POS.",
    "tool_name": "api_replacement_pos_finalize"
  },
  {
    "name": "repair-invoices-list",
    "route": "/pos/repair/invoices/",
    "methods": [
      "GET"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "List all repair invoices (invoices from Repair shops with Repair records)",
    "tool_name": "api_repair_invoices_list"
  },
  {
    "name": "repair-status-choices",
    "route": "/pos/repair/status-choices/",
    "methods": [
      "GET"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Return repair status choices from the Repair model for use in dropdowns.",
    "tool_name": "api_repair_status_choices"
  },
  {
    "name": "repair-device-models",
    "route": "/pos/repair/device-models/",
    "methods": [
      "GET"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Return distinct device model names from Repair records, optionally filtered by search.",
    "tool_name": "api_repair_device_models"
  },
  {
    "name": "find-repair-invoice-by-barcode",
    "route": "/pos/repair/invoices/find-by-barcode/",
    "methods": [
      "GET"
    ],
    "module": "pos",
    "path_params": [],
    "doc": "Find repair invoice by repair barcode",
    "tool_name": "api_find_repair_invoice_by_barcode"
  },
  {
    "name": "update-repair-status",
    "route": "/pos/invoices/<int:pk>/update-repair-status/",
    "methods": [
      "PATCH"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Update repair status",
    "tool_name": "api_update_repair_status"
  },
  {
    "name": "update-repair",
    "route": "/pos/invoices/<int:pk>/update-repair/",
    "methods": [
      "PATCH"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Update repair registration details (contact_no, model_name, description, booking_amount, delivery_date).",
    "tool_name": "api_update_repair"
  },
  {
    "name": "generate-repair-label",
    "route": "/pos/invoices/<int:pk>/generate-repair-label/",
    "methods": [
      "POST"
    ],
    "module": "pos",
    "path_params": [
      "pk"
    ],
    "doc": "Generate barcode label for a repair invoice via Azure and wait until the PNG is ready.",
    "tool_name": "api_generate_repair_label"
  },
  {
    "name": "credit-customer-list-create",
    "route": "/credit/customers/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "",
    "tool_name": "api_credit_customer_list_create"
  },
  {
    "name": "credit-customer-groups-list",
    "route": "/credit/customers/groups/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "Customer groups used on credit customers (always includes Credit group).",
    "tool_name": "api_credit_customer_groups_list"
  },
  {
    "name": "credit-customer-search",
    "route": "/credit/customers/search/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "Merge CreditCustomer + parties.Customer results for the POS picker.",
    "tool_name": "api_credit_customer_search"
  },
  {
    "name": "credit-customer-ensure",
    "route": "/credit/customers/ensure/",
    "methods": [
      "POST"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "Ensure a CreditCustomer exists for a parties customer or create credit-only.",
    "tool_name": "api_credit_customer_ensure"
  },
  {
    "name": "credit-customer-detail",
    "route": "/credit/customers/<int:pk>/",
    "methods": [
      "GET",
      "PATCH"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "Retrieve or update a CreditCustomer, optionally syncing name/phone to linked POS Customer.",
    "tool_name": "api_credit_customer_detail"
  },
  {
    "name": "credit-product-list-create",
    "route": "/credit/products/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "",
    "tool_name": "api_credit_product_list_create"
  },
  {
    "name": "credit-product-search",
    "route": "/credit/products/search/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "Product picker for Credit POS.",
    "tool_name": "api_credit_product_search"
  },
  {
    "name": "credit-cart-list-create",
    "route": "/credit/carts/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "",
    "tool_name": "api_credit_cart_list_create"
  },
  {
    "name": "credit-cart-detail",
    "route": "/credit/carts/<int:pk>/",
    "methods": [
      "GET",
      "PATCH",
      "DELETE"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_credit_cart_detail"
  },
  {
    "name": "credit-cart-items",
    "route": "/credit/carts/<int:pk>/items/",
    "methods": [
      "POST"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_credit_cart_items"
  },
  {
    "name": "credit-cart-item-detail",
    "route": "/credit/carts/<int:pk>/items/<int:item_id>/",
    "methods": [
      "PATCH",
      "DELETE"
    ],
    "module": "credit",
    "path_params": [
      "pk",
      "item_id"
    ],
    "doc": "",
    "tool_name": "api_credit_cart_item_detail"
  },
  {
    "name": "credit-cart-checkout",
    "route": "/credit/carts/<int:pk>/checkout/",
    "methods": [
      "POST"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_credit_cart_checkout"
  },
  {
    "name": "credit-invoice-list",
    "route": "/credit/invoices/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "",
    "tool_name": "api_credit_invoice_list"
  },
  {
    "name": "credit-invoices-summary",
    "route": "/credit/invoices/summary/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "KPI totals for credit invoices / returns with the same filters as list views.",
    "tool_name": "api_credit_invoices_summary"
  },
  {
    "name": "credit-invoice-detail",
    "route": "/credit/invoices/<int:pk>/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_credit_invoice_detail"
  },
  {
    "name": "credit-invoice-update",
    "route": "/credit/invoices/<int:pk>/update/",
    "methods": [
      "POST"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "Edit an open credit invoice (lines / notes) and apply ledger delta.",
    "tool_name": "api_credit_invoice_update"
  },
  {
    "name": "credit-invoice-void",
    "route": "/credit/invoices/<int:pk>/void/",
    "methods": [
      "POST"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_credit_invoice_void"
  },
  {
    "name": "credit-ledger-list",
    "route": "/credit/ledger/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "",
    "tool_name": "api_credit_ledger_list"
  },
  {
    "name": "credit-ledger-entry-create",
    "route": "/credit/ledger/entries/",
    "methods": [
      "POST"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "Manual credit / debit against a credit customer.",
    "tool_name": "api_credit_ledger_entry_create"
  },
  {
    "name": "credit-ledger-entry-detail",
    "route": "/credit/ledger/entries/<int:pk>/",
    "methods": [
      "PATCH",
      "DELETE"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "Update or delete a manual ledger entry (opening balance debit/credit).",
    "tool_name": "api_credit_ledger_entry_detail"
  },
  {
    "name": "credit-ledger-statement",
    "route": "/credit/ledger/statement/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "Classic account statement for one credit customer:",
    "tool_name": "api_credit_ledger_statement"
  },
  {
    "name": "credit-ledger-by-customer",
    "route": "/credit/ledger/by-customer/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "Summary list of credit customers with balances and collection status (ledger index).",
    "tool_name": "api_credit_ledger_by_customer"
  },
  {
    "name": "credit-ledger-export",
    "route": "/credit/ledger/export/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "Export payload for Credit Ledger PDF/Excel.",
    "tool_name": "api_credit_ledger_export"
  },
  {
    "name": "credit-ledger-collection-update",
    "route": "/credit/ledger/customers/<int:pk>/collection/",
    "methods": [
      "PATCH"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "Inline update of collection reason and/or next follow-up date.",
    "tool_name": "api_credit_ledger_collection_update"
  },
  {
    "name": "credit-ledger-collection-history",
    "route": "/credit/ledger/customers/<int:pk>/collection-history/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "Timeline of reason / follow-up changes for the clock history button.",
    "tool_name": "api_credit_ledger_collection_history"
  },
  {
    "name": "credit-ledger-customer-delete",
    "route": "/credit/ledger/customers/<int:pk>/delete/",
    "methods": [
      "GET",
      "DELETE"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "GET \u2014 preview counts before deleting an entire credit ledger account.",
    "tool_name": "api_credit_ledger_customer_delete"
  },
  {
    "name": "credit-return-sold-products",
    "route": "/credit/returns/sold-products/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "Search products sold on open credit invoices for a customer.",
    "tool_name": "api_credit_return_sold_products"
  },
  {
    "name": "credit-return-list-create",
    "route": "/credit/returns/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "",
    "tool_name": "api_credit_return_list_create"
  },
  {
    "name": "credit-return-detail",
    "route": "/credit/returns/<int:pk>/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_credit_return_detail"
  },
  {
    "name": "credit-return-update",
    "route": "/credit/returns/<int:pk>/update/",
    "methods": [
      "POST"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "Edit a completed credit return (lines / notes / date) and apply ledger delta.",
    "tool_name": "api_credit_return_update"
  },
  {
    "name": "credit-return-void",
    "route": "/credit/returns/<int:pk>/void/",
    "methods": [
      "POST"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "Void a completed credit return: reverse ledger credit, restore customer balance,",
    "tool_name": "api_credit_return_void"
  },
  {
    "name": "credit-payment-list-create",
    "route": "/credit/payments/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "credit",
    "path_params": [],
    "doc": "",
    "tool_name": "api_credit_payment_list_create"
  },
  {
    "name": "credit-payment-detail",
    "route": "/credit/payments/<int:pk>/",
    "methods": [
      "GET"
    ],
    "module": "credit",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_credit_payment_detail"
  },
  {
    "name": "sales-summary",
    "route": "/reports/sales-summary/",
    "methods": [
      "GET"
    ],
    "module": "reports",
    "path_params": [],
    "doc": "Sales summary report",
    "tool_name": "api_sales_summary"
  },
  {
    "name": "top-products",
    "route": "/reports/top-products/",
    "methods": [
      "GET"
    ],
    "module": "reports",
    "path_params": [],
    "doc": "Top selling products report",
    "tool_name": "api_top_products"
  },
  {
    "name": "inventory-summary",
    "route": "/reports/inventory-summary/",
    "methods": [
      "GET"
    ],
    "module": "reports",
    "path_params": [],
    "doc": "Inventory summary report - uses barcode-based calculations",
    "tool_name": "api_inventory_summary"
  },
  {
    "name": "revenue-report",
    "route": "/reports/revenue/",
    "methods": [
      "GET"
    ],
    "module": "reports",
    "path_params": [],
    "doc": "Revenue report with monthly breakdown",
    "tool_name": "api_revenue_report"
  },
  {
    "name": "customer-summary",
    "route": "/reports/customers/",
    "methods": [
      "GET"
    ],
    "module": "reports",
    "path_params": [],
    "doc": "Customer summary report",
    "tool_name": "api_customer_summary"
  },
  {
    "name": "stock-ordering-report",
    "route": "/reports/stock-ordering/",
    "methods": [
      "GET"
    ],
    "module": "reports",
    "path_params": [],
    "doc": "Stock ordering report (barcode-based) with Redis caching.",
    "tool_name": "api_stock_ordering_report"
  },
  {
    "name": "dashboard-kpis",
    "route": "/reports/dashboard-kpis/",
    "methods": [
      "GET"
    ],
    "module": "reports",
    "path_params": [],
    "doc": "Dashboard KPIs (date range on invoice.created_at date, expense.expense_date).",
    "tool_name": "api_dashboard_kpis"
  },
  {
    "name": "overall-profit-billing-period-details",
    "route": "/reports/overall-profit-billing-period-details/",
    "methods": [
      "GET"
    ],
    "module": "reports",
    "path_params": [],
    "doc": "Detailed invoices used for \"Overall profit (11th \u2192 10th month)\" KPI.",
    "tool_name": "api_overall_profit_billing_period_details"
  },
  {
    "name": "overall-pending-invoice-details",
    "route": "/reports/overall-pending-invoice-details/",
    "methods": [
      "GET"
    ],
    "module": "reports",
    "path_params": [],
    "doc": "Detailed rows for Dashboard KPI: Overall pending invoice amount (all-time, non-repair, invoice_type=pending).",
    "tool_name": "api_overall_pending_invoice_details"
  },
  {
    "name": "wholesale-pending-cleared-details",
    "route": "/reports/wholesale-pending-cleared-details/",
    "methods": [
      "GET"
    ],
    "module": "reports",
    "path_params": [],
    "doc": "Detailed rows for Dashboard KPI: Wholesale pending cleared in period (billing window containing date_to).",
    "tool_name": "api_wholesale_pending_cleared_details"
  },
  {
    "name": "salary-book-login",
    "route": "/salary-book/auth/login/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_login"
  },
  {
    "name": "salary-book-refresh",
    "route": "/salary-book/auth/refresh/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_refresh"
  },
  {
    "name": "salary-book-me",
    "route": "/salary-book/auth/me/",
    "methods": [
      "GET",
      "PATCH"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_me"
  },
  {
    "name": "salary-book-change-password",
    "route": "/salary-book/auth/change-password/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_change_password"
  },
  {
    "name": "salary-book-dashboard",
    "route": "/salary-book/dashboard/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_dashboard"
  },
  {
    "name": "salary-book-calendar",
    "route": "/salary-book/calendar/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_calendar"
  },
  {
    "name": "salary-book-holiday-list-create",
    "route": "/salary-book/holidays/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_holiday_list_create"
  },
  {
    "name": "salary-book-holiday-detail",
    "route": "/salary-book/holidays/<int:pk>/",
    "methods": [
      "DELETE"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_holiday_detail"
  },
  {
    "name": "salary-book-settings",
    "route": "/salary-book/settings/",
    "methods": [
      "GET",
      "PATCH"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_settings"
  },
  {
    "name": "salary-book-settings-logo",
    "route": "/salary-book/settings/logo/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_settings_logo"
  },
  {
    "name": "salary-book-employee-list-create",
    "route": "/salary-book/employees/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_employee_list_create"
  },
  {
    "name": "salary-book-employee-detail",
    "route": "/salary-book/employees/<int:pk>/",
    "methods": [
      "GET",
      "PATCH",
      "DELETE"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_employee_detail"
  },
  {
    "name": "salary-book-employee-photo",
    "route": "/salary-book/employees/<int:pk>/photo/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_employee_photo"
  },
  {
    "name": "salary-book-employee-attendance",
    "route": "/salary-book/employees/<int:pk>/attendance/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_employee_attendance"
  },
  {
    "name": "salary-book-employee-leaves",
    "route": "/salary-book/employees/<int:pk>/leaves/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_employee_leaves"
  },
  {
    "name": "salary-book-employee-advances",
    "route": "/salary-book/employees/<int:pk>/advances/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "Ledger-style advance history for one employee (optional year/month filter).",
    "tool_name": "api_salary_book_employee_advances"
  },
  {
    "name": "salary-book-employee-advance-reset-opening",
    "route": "/salary-book/employees/<int:pk>/advances/reset-opening/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "Hard-delete all advances for an employee, then optionally create one ACTIVE",
    "tool_name": "api_salary_book_employee_advance_reset_opening"
  },
  {
    "name": "salary-book-employee-salaries",
    "route": "/salary-book/employees/<int:pk>/salaries/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_employee_salaries"
  },
  {
    "name": "salary-book-employee-settle",
    "route": "/salary-book/employees/<int:pk>/settle/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "Settle one salary cycle for an employee:",
    "tool_name": "api_salary_book_employee_settle"
  },
  {
    "name": "salary-book-employee-attendance-rules",
    "route": "/salary-book/employees/<int:pk>/attendance-rules/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_employee_attendance_rules"
  },
  {
    "name": "salary-book-employee-attendance-rule-detail",
    "route": "/salary-book/employees/<int:pk>/attendance-rules/<int:rule_id>/",
    "methods": [
      "GET",
      "PATCH",
      "DELETE"
    ],
    "module": "salary_book",
    "path_params": [
      "pk",
      "rule_id"
    ],
    "doc": "",
    "tool_name": "api_salary_book_employee_attendance_rule_detail"
  },
  {
    "name": "salary-book-attendance-list-create",
    "route": "/salary-book/attendance/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_attendance_list_create"
  },
  {
    "name": "salary-book-attendance-detail",
    "route": "/salary-book/attendance/<int:pk>/",
    "methods": [
      "GET",
      "PATCH"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_attendance_detail"
  },
  {
    "name": "salary-book-attendance-photo",
    "route": "/salary-book/attendance/<int:pk>/photo/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_attendance_photo"
  },
  {
    "name": "salary-book-leave-list-create",
    "route": "/salary-book/leaves/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_leave_list_create"
  },
  {
    "name": "salary-book-leave-void",
    "route": "/salary-book/leaves/<int:pk>/void/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_leave_void"
  },
  {
    "name": "salary-book-advance-list-create",
    "route": "/salary-book/advances/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_advance_list_create"
  },
  {
    "name": "salary-book-advance-void",
    "route": "/salary-book/advances/<int:pk>/void/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_advance_void"
  },
  {
    "name": "salary-book-advance-unvoid",
    "route": "/salary-book/advances/<int:pk>/unvoid/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "Restore a voided advance to ACTIVE so it deducts from salary again.",
    "tool_name": "api_salary_book_advance_unvoid"
  },
  {
    "name": "salary-book-advance-mark-paid",
    "route": "/salary-book/advances/<int:pk>/mark-paid/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "Mark an advance as paid (full or partial).",
    "tool_name": "api_salary_book_advance_mark_paid"
  },
  {
    "name": "salary-book-advance-mark-unpaid",
    "route": "/salary-book/advances/<int:pk>/mark-unpaid/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "Restore a paid advance to ACTIVE so it deducts from salary again.",
    "tool_name": "api_salary_book_advance_mark_unpaid"
  },
  {
    "name": "salary-book-mtshop-customers",
    "route": "/salary-book/mtshop-customers/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "List MTSHOP / Shop Boys customers for linking to Salary Book employees.",
    "tool_name": "api_salary_book_mtshop_customers"
  },
  {
    "name": "salary-book-salary-list",
    "route": "/salary-book/salaries/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_salary_list"
  },
  {
    "name": "salary-book-salary-generate",
    "route": "/salary-book/salaries/generate/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_salary_generate"
  },
  {
    "name": "salary-book-salary-detail",
    "route": "/salary-book/salaries/<int:pk>/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_salary_detail"
  },
  {
    "name": "salary-book-salary-finalize",
    "route": "/salary-book/salaries/<int:pk>/finalize/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_salary_finalize"
  },
  {
    "name": "salary-book-salary-reopen",
    "route": "/salary-book/salaries/<int:pk>/reopen/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_salary_reopen"
  },
  {
    "name": "salary-book-payment-list-create",
    "route": "/salary-book/payments/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_payment_list_create"
  },
  {
    "name": "salary-book-payment-void",
    "route": "/salary-book/payments/<int:pk>/void/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_payment_void"
  },
  {
    "name": "salary-book-report-attendance",
    "route": "/salary-book/reports/attendance/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_report_attendance"
  },
  {
    "name": "salary-book-report-leaves",
    "route": "/salary-book/reports/leaves/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_report_leaves"
  },
  {
    "name": "salary-book-report-advances",
    "route": "/salary-book/reports/advances/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_report_advances"
  },
  {
    "name": "salary-book-report-salaries",
    "route": "/salary-book/reports/salaries/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_report_salaries"
  },
  {
    "name": "salary-book-device-list",
    "route": "/salary-book/devices/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_device_list"
  },
  {
    "name": "salary-book-device-sync-mappings",
    "route": "/salary-book/devices/<int:pk>/sync-mappings/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_device_sync_mappings"
  },
  {
    "name": "salary-book-device-push-employees",
    "route": "/salary-book/devices/<int:pk>/push-employees/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "Create PIN mappings for every ACTIVE Salary Book employee (EMP-001 \u2192 PIN 1)",
    "tool_name": "api_salary_book_device_push_employees"
  },
  {
    "name": "salary-book-mapping-list",
    "route": "/salary-book/device-mappings/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_mapping_list"
  },
  {
    "name": "salary-book-mapping-detail",
    "route": "/salary-book/device-mappings/<int:pk>/",
    "methods": [
      "GET",
      "PATCH",
      "DELETE"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_salary_book_mapping_detail"
  },
  {
    "name": "salary-book-mapping-sync",
    "route": "/salary-book/device-mappings/<int:pk>/sync/",
    "methods": [
      "POST"
    ],
    "module": "salary_book",
    "path_params": [
      "pk"
    ],
    "doc": "Re-queue USERINFO register for this mapping (no fingerprint/password).",
    "tool_name": "api_salary_book_mapping_sync"
  },
  {
    "name": "salary-book-device-commands",
    "route": "/salary-book/device-commands/",
    "methods": [
      "GET"
    ],
    "module": "salary_book",
    "path_params": [],
    "doc": "",
    "tool_name": "api_salary_book_device_commands"
  },
  {
    "name": "waba-group-list-create",
    "route": "/waba/groups/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "waba",
    "path_params": [],
    "doc": "",
    "tool_name": "api_waba_group_list_create"
  },
  {
    "name": "waba-group-detail",
    "route": "/waba/groups/<int:pk>/",
    "methods": [
      "GET",
      "PUT",
      "PATCH",
      "DELETE"
    ],
    "module": "waba",
    "path_params": [
      "pk"
    ],
    "doc": "",
    "tool_name": "api_waba_group_detail"
  },
  {
    "name": "waba-group-check-membership",
    "route": "/waba/groups/<int:pk>/check-membership/",
    "methods": [
      "POST"
    ],
    "module": "waba",
    "path_params": [
      "pk"
    ],
    "doc": "Check if our WhatsApp session is already added to this group and extract its @g.us JID.",
    "tool_name": "api_waba_group_check_membership"
  },
  {
    "name": "waba-customer-groups",
    "route": "/waba/customer-groups/",
    "methods": [
      "GET",
      "POST",
      "DELETE"
    ],
    "module": "waba",
    "path_params": [],
    "doc": "List, create/upsert, or delete Customer <-> WABAGroup tagged bindings.",
    "tool_name": "api_waba_customer_groups"
  },
  {
    "name": "waba-catalog-links",
    "route": "/waba/catalog-links/",
    "methods": [
      "POST"
    ],
    "module": "waba",
    "path_params": [],
    "doc": "Link Categories and/or Brands to a WABAGroup for 10:00 AM daily stock updates.",
    "tool_name": "api_waba_catalog_links"
  },
  {
    "name": "waba-sync-mt-employees",
    "route": "/waba/sync-mt-employees/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "waba",
    "path_params": [],
    "doc": "Inspect (GET) or synchronize (POST) the 1:1 relation between MTSHOP Customers and Salary Book Employees.",
    "tool_name": "api_waba_sync_mt_employees"
  },
  {
    "name": "waba-attendance-notify",
    "route": "/waba/attendance/notify/",
    "methods": [
      "POST"
    ],
    "module": "waba",
    "path_params": [],
    "doc": "Trigger or simulate an attendance check-in/check-out WABA group notification.",
    "tool_name": "api_waba_attendance_notify"
  },
  {
    "name": "waba-stock-updates-dispatch",
    "route": "/waba/stock-updates/dispatch/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "waba",
    "path_params": [],
    "doc": "Preview (GET) or dispatch (POST) Category/Brand stock updates to linked WABA Groups.",
    "tool_name": "api_waba_stock_updates_dispatch"
  },
  {
    "name": "waba-payment-reminders",
    "route": "/waba/payment-reminders/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "waba",
    "path_params": [],
    "doc": "List due payment reminders (GET) or create + optionally WhatsApp-dispatch a payment reminder (POST).",
    "tool_name": "api_waba_payment_reminders"
  },
  {
    "name": "waba-payment-reminder-send",
    "route": "/waba/payment-reminders/<int:reminder_id>/send/",
    "methods": [
      "POST"
    ],
    "module": "waba",
    "path_params": [
      "reminder_id"
    ],
    "doc": "",
    "tool_name": "api_waba_payment_reminder_send"
  },
  {
    "name": "waba-credit-invoice-photo",
    "route": "/waba/credit-invoices/<int:invoice_id>/photo/",
    "methods": [
      "GET",
      "POST"
    ],
    "module": "waba",
    "path_params": [
      "invoice_id"
    ],
    "doc": "GET: targets + stored Photo info. POST: upload the UI 'Photo' PNG page(s) and send to the linked WABAGroup(s).",
    "tool_name": "api_waba_credit_invoice_photo"
  },
  {
    "name": "waba-credit-invoice-image",
    "route": "/waba/credit-invoices/<int:invoice_id>/image/",
    "methods": [
      "GET"
    ],
    "module": "waba",
    "path_params": [
      "invoice_id"
    ],
    "doc": "Return a stored UI Photo page (?page=N, default 1) as image/png, or base64 JSON with ?as=base64.",
    "tool_name": "api_waba_credit_invoice_image"
  },
  {
    "name": "waba-credit-invoice-send",
    "route": "/waba/credit-invoices/<int:invoice_id>/send-to-group/",
    "methods": [
      "POST"
    ],
    "module": "waba",
    "path_params": [
      "invoice_id"
    ],
    "doc": "Re-send the stored UI Photo page(s) to the customer's linked WABAGroup (or explicit waba_group_id).",
    "tool_name": "api_waba_credit_invoice_send"
  },
  {
    "name": "waba-credit-ledger-photo",
    "route": "/waba/credit-ledger/<int:customer_id>/photo/",
    "methods": [
      "POST"
    ],
    "module": "waba",
    "path_params": [
      "customer_id"
    ],
    "doc": "Upload multi-page Credit Ledger Photo PNG(s) and send them to the customer's linked WhatsApp group(s).",
    "tool_name": "api_waba_credit_ledger_photo"
  },
  {
    "name": "waba-pos-invoice-photo",
    "route": "/waba/invoices/<int:invoice_id>/photo/",
    "methods": [
      "POST"
    ],
    "module": "waba",
    "path_params": [
      "invoice_id"
    ],
    "doc": "Upload multi-page POS Invoice Photo PNG(s) and send them to the customer's linked WhatsApp group(s).",
    "tool_name": "api_waba_pos_invoice_photo"
  },
  {
    "name": "waba-pos-invoice-auto-dispatch",
    "route": "/waba/invoices/<int:invoice_id>/auto-dispatch/",
    "methods": [
      "POST"
    ],
    "module": "waba",
    "path_params": [
      "invoice_id"
    ],
    "doc": "Render POS/Repair Invoice PNG(s) via Playwright and dispatch to credit_invoice or mt_group.",
    "tool_name": "api_waba_pos_invoice_auto_dispatch"
  },
  {
    "name": "waba-payment-send-ledger",
    "route": "/waba/payments/send-to-bills-group/",
    "methods": [
      "POST"
    ],
    "module": "waba",
    "path_params": [],
    "doc": "Render customer Credit Ledger PNG(s) as-is and dispatch with Summary + Last 5 Transactions caption.",
    "tool_name": "api_waba_payment_send_ledger"
  },
  {
    "name": "waba-config",
    "route": "/waba/config/",
    "methods": [
      "GET",
      "PATCH"
    ],
    "module": "waba",
    "path_params": [],
    "doc": "Get or update Manish Traders WABA routing & matching rules.",
    "tool_name": "api_waba_config"
  },
  {
    "name": "waba-dispatch-logs",
    "route": "/waba/logs/",
    "methods": [
      "GET"
    ],
    "module": "waba",
    "path_params": [],
    "doc": "",
    "tool_name": "api_waba_dispatch_logs"
  }
]
