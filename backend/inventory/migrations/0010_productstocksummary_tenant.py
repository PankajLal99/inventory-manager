import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("inventory", "0009_remove_stock_unique_stock_product_variant_store_warehouse_and_more"),
        ("platform_admin", "0002_backfill_existing_business_rows"),
    ]

    operations = [
        migrations.AddField(
            model_name="productstocksummary",
            name="tenant",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="%(app_label)s_%(class)s_rows",
                to="platform_admin.tenant",
            ),
        ),
    ]
