from django.db import migrations


CREATE_VIEW_SQL = """
DROP VIEW IF EXISTS product_stock_summary_view;
CREATE VIEW product_stock_summary_view AS
SELECT
    p.id AS product_id,
    p.name AS product_name,
    COALESCE(p.sku, '') AS sku,
    p.category_id,
    COALESCE(c.name, '') AS category_name,
    p.brand_id,
    COALESCE(b.name, '') AS brand_name,
    p.track_inventory,
    COALESCE(p.low_stock_threshold, 0) AS low_stock_threshold,
    p.is_active,
    p.updated_at,
    COALESCE(bc.available_barcodes, 0) AS total_stock,
    COALESCE(bc.sold_count, 0) AS sold_count,
    COALESCE(bc.defective_count, 0) AS defective_count,
    COALESCE(bc.in_cart_count, 0) AS in_cart_count,
    COALESCE(pi.shop_allocated, 0) AS shop_allocated,
    COALESCE(pi.warehouse_allocated, 0) AS warehouse_allocated,
    CASE
        WHEN COALESCE(bc.available_barcodes, 0) - COALESCE(pi.warehouse_allocated, 0) > 0
        THEN COALESCE(bc.available_barcodes, 0) - COALESCE(pi.warehouse_allocated, 0)
        ELSE 0
    END AS available_quantity,
    CASE
        WHEN COALESCE(bc.available_barcodes, 0) < COALESCE(pi.warehouse_allocated, 0)
        THEN COALESCE(bc.available_barcodes, 0)
        ELSE COALESCE(pi.warehouse_allocated, 0)
    END AS warehouse_stock,
    COALESCE(pi.max_purchase_price, 0) AS purchase_price,
    COALESCE(pi.max_selling_price, 0) AS selling_price,
    CASE
        WHEN COALESCE(bc.available_barcodes, 0) = 0 THEN 'out_of_stock'
        WHEN COALESCE(p.low_stock_threshold, 0) > 0
             AND COALESCE(bc.available_barcodes, 0) <= COALESCE(p.low_stock_threshold, 0) THEN 'low_stock'
        ELSE 'in_stock'
    END AS stock_status
FROM products p
LEFT JOIN categories c ON c.id = p.category_id
LEFT JOIN brands b ON b.id = p.brand_id
LEFT JOIN (
    SELECT
        bar.product_id,
        SUM(
            CASE
                WHEN bar.tag IN ('new', 'returned')
                     AND (pur.id IS NULL OR (pur.status <> 'draft' AND pur.deleted_at IS NULL))
                     AND NOT EXISTS (
                         SELECT 1
                         FROM invoice_items ii
                         INNER JOIN invoices inv ON inv.id = ii.invoice_id
                         WHERE ii.barcode_id = bar.id
                           AND inv.status <> 'void'
                     )
                THEN 1 ELSE 0
            END
        ) AS available_barcodes,
        SUM(CASE WHEN bar.tag = 'sold' THEN 1 ELSE 0 END) AS sold_count,
        SUM(CASE WHEN bar.tag = 'defective' THEN 1 ELSE 0 END) AS defective_count,
        SUM(CASE WHEN bar.tag = 'in-cart' THEN 1 ELSE 0 END) AS in_cart_count
    FROM barcodes bar
    LEFT JOIN purchases pur ON pur.id = bar.purchase_id
    WHERE bar.deleted_at IS NULL
      AND bar.product_id IS NOT NULL
    GROUP BY bar.product_id
) bc ON bc.product_id = p.id
LEFT JOIN (
    SELECT
        pit.product_id,
        SUM(COALESCE(pit.shop_quantity, 0)) AS shop_allocated,
        SUM(COALESCE(pit.warehouse_quantity, 0)) AS warehouse_allocated,
        MAX(COALESCE(pit.unit_price, 0)) AS max_purchase_price,
        MAX(COALESCE(pit.selling_price, 0)) AS max_selling_price
    FROM purchase_items pit
    INNER JOIN purchases pur ON pur.id = pit.purchase_id
    WHERE pur.status = 'finalized'
      AND pur.deleted_at IS NULL
    GROUP BY pit.product_id
) pi ON pi.product_id = p.id
WHERE p.deleted_at IS NULL
  AND p.is_active = TRUE
  AND p.name NOT LIKE 'Other -%';
"""

DROP_VIEW_SQL = "DROP VIEW IF EXISTS product_stock_summary_view;"


class Migration(migrations.Migration):
    dependencies = [
        ('inventory', '0004_safer_fk_on_delete'),
        ('catalog', '0022_brand_waba_groups_category_waba_groups'),
        ('purchasing', '0011_safer_fk_on_delete'),
        ('pos', '0042_invoiceitem_actual_sold_unit_price_and_more'),
    ]

    operations = [
        migrations.RunSQL(
            sql=CREATE_VIEW_SQL,
            reverse_sql=DROP_VIEW_SQL,
        ),
    ]
