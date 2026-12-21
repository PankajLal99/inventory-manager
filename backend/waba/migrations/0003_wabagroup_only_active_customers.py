# Generated manually for WABAGroup.only_active_customers

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("waba", "0002_creditinvoicesnapshot"),
    ]

    operations = [
        migrations.AddField(
            model_name="wabagroup",
            name="only_active_customers",
            field=models.BooleanField(
                default=True,
                help_text="Only send to active customers even when group links exist",
            ),
        ),
    ]
