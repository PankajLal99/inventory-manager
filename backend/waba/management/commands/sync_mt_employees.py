import json
from django.core.management.base import BaseCommand
from backend.waba.services import sync_mt_group_customers_and_employees


class Command(BaseCommand):
    help = 'Synchronize 1:1 relation between MTSHOP Customers and Salary Book Employees'

    def handle(self, *args, **options):
        summary = sync_mt_group_customers_and_employees()
        self.stdout.write(self.style.SUCCESS(json.dumps(summary, indent=2)))
