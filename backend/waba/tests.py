"""Automated unit and integration tests for backend.waba and MCP product search auth."""

from __future__ import annotations

import hashlib
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from backend.catalog.models import Brand, Category, Product
from backend.credit.models import CreditCustomer, CreditInvoice
from backend.inventory.models import Stock
from backend.locations.models import Store
from backend.parties.models import Customer, CustomerGroup, PaymentReminder
from backend.salary_book.models import Attendance, Employee
from .models import CreditInvoiceSnapshot, CustomerWABAGroup, WABADispatchLog, WABAGroup
from .services import (
    build_and_dispatch_stock_updates,
    dispatch_credit_invoice_image,
    dispatch_payment_reminder,
    notify_attendance_event,
    resolve_customer_groups_for_tag,
    sync_mt_group_customers_and_employees,
)

# Minimal valid 1x1 PNG bytes for UI Photo snapshot upload tests
TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00"
    b"\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _DummyHTTPResp:
    def __init__(self, payload: bytes):
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class WabaAndMcpIntegrationTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_user(
            username="waba_test_admin",
            password="StrongPassword!123",
            email="waba_admin@example.com",
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.admin)

        self.mt_group, _ = CustomerGroup.objects.get_or_create(name="MTSHOP")
        self.store = Store.objects.create(name="Manish Traders", code="MT-TST", shop_type="wholesale")

    def test_sync_mt_group_customers_and_employees_and_signal(self):
        # Pre-existing legacy records created before signals existed should still link & backfill via sync command
        cust = Customer(
            name="RAVI SHARMA MT SHOP",
            phone="",
            customer_group=self.mt_group,
            is_active=True,
        )
        cust._skip_waba_sync = True
        cust.save()
        emp = Employee(
            employee_id="EMP-T01",
            name="Ravi Sharma",
            mobile="9876543210",
            date_of_joining=date(2026, 1, 1),
            monthly_salary=Decimal("12000.00"),
            status=Employee.STATUS_ACTIVE,
        )
        emp._skip_waba_sync = True
        emp.save()

        summary = sync_mt_group_customers_and_employees()
        emp.refresh_from_db()
        cust.refresh_from_db()

        self.assertEqual(emp.mtshop_customer_id, cust.id)
        self.assertEqual(cust.phone, "9876543210")
        self.assertGreaterEqual(summary["phones_backfilled"], 1)

        # Adding an active MTSHOP customer with phone triggers post_save sync automatically
        cust2 = Customer.objects.create(
            name="AMIT VERMA MT SHOP",
            phone="9811122233",
            customer_group=self.mt_group,
            is_active=True,
        )
        emp2 = Employee.objects.filter(mtshop_customer=cust2).first()
        self.assertIsNotNone(emp2)
        self.assertEqual(emp2.mobile, "9811122233")

        # Repeat sync is idempotent
        second = sync_mt_group_customers_and_employees()
        self.assertEqual(second["created_customers"], 0)
        self.assertEqual(second["created_employees"], 0)

    def test_waba_group_customer_tag_resolution_and_catalog_links(self):
        att_grp = WABAGroup.objects.create(
            name="MT Attendance Alerts",
            group_jid="120363000111@g.us",
            tag=WABAGroup.TAG_ATTENDANCE,
            extra_tags=["mt_group"],
            auto_send_attendance=True,
        )
        inv_grp = WABAGroup.objects.create(
            name="Wholesale Invoices",
            group_jid="120363000222@g.us",
            tag=WABAGroup.TAG_INVOICE,
        )
        cust = Customer.objects.create(
            name="DEEPAK MOBILE",
            phone="9822233344",
            customer_group=self.mt_group,
        )
        CustomerWABAGroup.objects.create(
            customer=cust,
            waba_group=att_grp,
            tag="attendance",
            notify_on_checkin=True,
            notify_on_invoice=False,
        )
        CustomerWABAGroup.objects.create(
            customer=cust,
            waba_group=inv_grp,
            tag="credit_invoice",
            notify_on_invoice=True,
        )

        self.assertEqual([g.id for g in resolve_customer_groups_for_tag(cust, {"attendance"}, "notify_on_checkin")], [att_grp.id])
        self.assertEqual([g.id for g in resolve_customer_groups_for_tag(cust, {"credit_invoice"}, "notify_on_invoice")], [inv_grp.id])

        cat = Category.objects.create(name="iPhone Folders")
        brand = Brand.objects.create(name="Apple Spare")
        stock_grp = WABAGroup.objects.create(
            name="Apple Folder Stock Broadcast",
            group_jid="120363000333@g.us",
            tag=WABAGroup.TAG_STOCK,
            auto_post_stock_morning=True,
        )
        resp = self.client.post(
            "/api/v1/waba/catalog-links/",
            {
                "waba_group_id": stock_grp.id,
                "category_ids": [cat.id],
                "brand_ids": [brand.id],
                "auto_post_stock_morning": True,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn(stock_grp, list(cat.waba_groups.all()))
        self.assertIn(stock_grp, list(brand.waba_groups.all()))

    @patch("urllib.request.urlopen")
    def test_attendance_notification_dispatch_and_deduplication(self, mock_urlopen):
        mock_urlopen.return_value = _DummyHTTPResp(b'{"status": "sent", "target": "120363000111@g.us"}')
        cust = Customer.objects.create(name="SURESH KUMAR MT SHOP", phone="9833344455", customer_group=self.mt_group)
        emp = cust.salary_book_employee
        grp = WABAGroup.objects.create(
            name="MT Checkin Group",
            group_jid="120363000111@g.us",
            tag=WABAGroup.TAG_ATTENDANCE,
            auto_send_attendance=True,
        )
        att = Attendance(
            employee=emp,
            date=date(2026, 12, 10),
            status=Attendance.STATUS_PRESENT,
            check_in_time=timezone.now(),
            is_late=False,
        )

        logs1 = notify_attendance_event(att, event_type="checkin", force=False)
        self.assertEqual(len(logs1), 1)
        self.assertEqual(logs1[0].status, "sent")
        self.assertIn("SURESH KUMAR", logs1[0].message_text)
        self.assertEqual(logs1[0].waba_group_id, grp.id)

        # Second check-in same day deduplicates without hitting IntraFlow again
        logs2 = notify_attendance_event(att, event_type="checkin", force=False)
        self.assertEqual(len(logs2), 1)
        self.assertEqual(logs2[0].id, logs1[0].id)
        self.assertEqual(mock_urlopen.call_count, 1)

    @patch("urllib.request.urlopen")
    def test_morning_stock_broadcast_excludes_cost_and_respects_daily_dedupe(self, mock_urlopen):
        mock_urlopen.return_value = _DummyHTTPResp(b'{"status": "sent"}')
        cat = Category.objects.create(name="OLED Folders")
        brand = Brand.objects.create(name="DD OLED")
        prod = Product.objects.create(
            name="iPhone 14 Pro DD OLED Folder",
            sku="SKU-14P-OLED",
            category=cat,
            brand=brand,
            is_active=True,
        )
        Stock.objects.create(product=prod, store=self.store, quantity=Decimal("14.000"), reserved_quantity=Decimal("2.000"))

        grp = WABAGroup.objects.create(
            name="Daily Dealers Stock",
            group_jid="120363000444@g.us",
            tag=WABAGroup.TAG_STOCK,
            auto_post_stock_morning=True,
        )
        grp.categories.add(cat)

        res1 = build_and_dispatch_stock_updates(only_due_morning=True, force=False)
        self.assertEqual(len(res1), 1)
        self.assertEqual(res1[0]["status"], "sent")
        self.assertIn("iPhone 14 Pro DD OLED Folder", res1[0]["message"])
        self.assertIn("12 pcs", res1[0]["message"])
        self.assertNotIn("purchase_price", res1[0]["message"].lower())
        self.assertNotIn("SKU-14P-OLED", res1[0]["message"])

        # Same day only_due_morning=True skips because last_stock_posted_date is today
        res2 = build_and_dispatch_stock_updates(only_due_morning=True, force=False)
        self.assertEqual(res2, [])
        self.assertEqual(mock_urlopen.call_count, 1)

    @patch("urllib.request.urlopen")
    def test_payment_reminder_dispatch(self, mock_urlopen):
        mock_urlopen.return_value = _DummyHTTPResp(b'{"status": "sent"}')
        cust = Customer.objects.create(name="RAHUL TELECOM", phone="9844455566")
        grp = WABAGroup.objects.create(name="Rahul Collections", group_jid="120363000555@g.us", tag=WABAGroup.TAG_REMINDER)
        CustomerWABAGroup.objects.create(customer=cust, waba_group=grp, tag="payment_reminder", notify_on_reminder=True)
        rem = PaymentReminder.objects.create(
            customer=cust,
            due_date=date.today() + timedelta(days=2),
            due_amount=Decimal("4250.50"),
        )
        logs = dispatch_payment_reminder(rem)
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0].status, "sent")
        self.assertIn("4,250.50", logs[0].message_text)
        self.assertEqual(logs[0].waba_group_id, grp.id)

    @patch("urllib.request.urlopen")
    def test_credit_invoice_browser_photo_upload_and_multipage_send(self, mock_urlopen):
        mock_urlopen.return_value = _DummyHTTPResp(b'{"status": "sent"}')
        with tempfile.TemporaryDirectory() as tmp_media, override_settings(MEDIA_ROOT=tmp_media):
            party = Customer.objects.create(name="CITY MOBILE", phone="9855566677")
            grp = WABAGroup.objects.create(
                name="City Mobile Billing",
                group_jid="120363000666@g.us",
                tag=WABAGroup.TAG_INVOICE,
            )
            CustomerWABAGroup.objects.create(
                customer=party,
                waba_group=grp,
                tag="credit_invoice",
                notify_on_invoice=True,
            )
            cred_cust = CreditCustomer.objects.create(name="CITY MOBILE", phone="9855566677", linked_customer=party)
            inv = CreditInvoice.objects.create(
                invoice_number="CR-TEST-1001",
                store=self.store,
                customer=cred_cust,
                subtotal=Decimal("2600.00"),
                total=Decimal("2600.00"),
            )

            # Confirm GET /photo/ returns targets=1 and has_photo=False before upload
            meta_before = self.client.get(f"/api/v1/waba/credit-invoices/{inv.id}/photo/")
            self.assertEqual(meta_before.status_code, 200)
            self.assertEqual(meta_before.json()["targets"], 1)
            self.assertFalse(meta_before.json()["has_photo"])

            # Non-PNG rejected cleanly
            bad_res = self.client.post(
                f"/api/v1/waba/credit-invoices/{inv.id}/photo/",
                {"image": SimpleUploadedFile("bad.txt", b"not-a-png", content_type="text/plain"), "send": "false"},
                format="multipart",
            )
            self.assertEqual(bad_res.status_code, 400)

            # Upload 2 UI Photo pages and send=true
            p1 = SimpleUploadedFile("p1.png", TINY_PNG, content_type="image/png")
            p2 = SimpleUploadedFile("p2.png", TINY_PNG, content_type="image/png")
            up_res = self.client.post(
                f"/api/v1/waba/credit-invoices/{inv.id}/photo/",
                {"image": [p1, p2], "send": "true"},
                format="multipart",
            )
            self.assertEqual(up_res.status_code, 201)
            up_data = up_res.json()
            self.assertEqual(up_data["pages"], 2)
            self.assertEqual(up_data["dispatched_count"], 2)
            self.assertEqual(CreditInvoiceSnapshot.objects.filter(invoice=inv).count(), 2)
            self.assertEqual(mock_urlopen.call_count, 2)

            # Retrieve base64 JSON without hitting DRF ?format=404 collision
            b64_res = self.client.get(f"/api/v1/waba/credit-invoices/{inv.id}/image/?page=2&as=base64")
            self.assertEqual(b64_res.status_code, 200)
            self.assertEqual(b64_res.json()["page"], 2)
            self.assertEqual(b64_res.json()["page_count"], 2)

            # Re-send from stored snapshot
            logs = dispatch_credit_invoice_image(inv, force=True)
            self.assertEqual(len(logs), 2)
            self.assertIn("Page 1 of 2", logs[0].message_text)
            self.assertIn("page 2 of 2", logs[1].message_text)

    def test_mcp_service_auth_allows_product_global_search_only(self):
        User = get_user_model()
        svc_user = User.objects.create(username="mcp_svc_test", is_active=True, is_staff=False, is_superuser=False)
        svc_user.set_unusable_password()
        svc_user.save()
        Product.objects.create(name="iPhone 14 Pro Max Folder", sku="SKU-14PM", is_active=True)

        raw_key = "A" * 48
        digest = hashlib.sha256(raw_key.encode("ascii")).hexdigest()
        client = APIClient()
        with override_settings(
            MCP_SERVICE_USERNAME="mcp_svc_test",
            MCP_SERVICE_KEY_SHA256=digest,
            MCP_SERVICE_ADMIN_ACCESS=False,
        ):
            ok = client.get(
                "/api/v1/search/?q=14+Pro&type=product",
                HTTP_AUTHORIZATION=f"MCP {raw_key}",
            )
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(len(ok.json()["products"]), 1)

            denied = client.get(
                "/api/v1/search/?q=14+Pro&type=all",
                HTTP_AUTHORIZATION=f"MCP {raw_key}",
            )
            self.assertEqual(denied.status_code, 403)

    def test_only_active_customers_and_queued_dedupe_and_duplicate_link_validation(self):
        from backend.waba.serializers import WABAGroupSerializer
        from backend.waba.services import dispatch_to_intraflow

        cust = Customer.objects.create(name="INACTIVE TEST", phone="9999900001", is_active=False)
        grp = WABAGroup.objects.create(
            name="ACTIVE ONLY GRP",
            tag="attendance_checkin",
            group_link="https://chat.whatsapp.com/AbCdEfGhIjKlMnOpQrStUv",
            group_jid="120363999999999999@g.us",
            only_active_customers=True,
        )
        CustomerWABAGroup.objects.create(customer=cust, waba_group=grp, tag="attendance_checkin", notify_on_checkin=True)
        self.assertEqual(resolve_customer_groups_for_tag(cust, {"attendance"}, "notify_on_checkin"), [])

        grp.only_active_customers = False
        grp.save(update_fields=["only_active_customers"])
        self.assertEqual([g.id for g in resolve_customer_groups_for_tag(cust, {"attendance"}, "notify_on_checkin")], [grp.id])

        # Duplicate invite link or JID rejected
        ser = WABAGroupSerializer(data={
            "name": "DUP GRP",
            "group_link": "https://chat.whatsapp.com/AbCdEfGhIjKlMnOpQrStUv?s=cl",
            "tag": "attendance_checkin",
        })
        self.assertFalse(ser.is_valid())
        self.assertIn("group_link", ser.errors)

        # Queued status deduplicates subsequent dispatch_to_intraflow calls
        with patch("backend.waba.services.urllib.request.urlopen") as mock_open:
            mock_open.return_value = _DummyHTTPResp(b'{"status": "queued"}')
            log1 = dispatch_to_intraflow(event_type="attendance_checkin", waba_group=grp, message_text="hi", dedupe_key="k1")
            log2 = dispatch_to_intraflow(event_type="attendance_checkin", waba_group=grp, message_text="hi", dedupe_key="k1")
            self.assertEqual(log1.id, log2.id)
            self.assertEqual(mock_open.call_count, 1)

    def test_multipage_credit_ledger_and_pos_invoice_photo_endpoints(self):
        from backend.pos.models import Invoice

        User = get_user_model()
        staff = User.objects.create_user(username="ledger_staff", password="p", is_staff=True)
        api = APIClient()
        api.force_authenticate(user=staff)

        cust = Customer.objects.create(name="LEDGER TEST", phone="9876501111", is_active=True)
        cc = CreditCustomer.objects.create(name="LEDGER TEST", linked_customer=cust, is_active=True)
        grp = WABAGroup.objects.create(
            name="LEDGER GRP",
            tag="credit_invoice",
            group_jid="120363888888888888@g.us",
        )
        CustomerWABAGroup.objects.create(
            customer=cust, waba_group=grp, tag="credit_invoice", notify_on_invoice=True, is_active=True
        )
        store = Store.objects.create(name="Main Store", code="MAIN")
        pos_inv = Invoice.objects.create(invoice_number="INV-9001", customer=cust, store=store, total=Decimal("250.00"))

        with patch("backend.waba.services.urllib.request.urlopen") as mock_open:
            mock_open.return_value = _DummyHTTPResp(b'{"status": "queued"}')
            r1 = api.post(
                f"/api/v1/waba/credit-ledger/{cc.id}/photo/",
                {
                    "image": [
                        SimpleUploadedFile("l1.png", TINY_PNG, content_type="image/png"),
                        SimpleUploadedFile("l2.png", TINY_PNG, content_type="image/png"),
                    ]
                },
                format="multipart",
            )
            self.assertEqual(r1.status_code, 201)
            self.assertEqual(r1.json()["pages"], 2)
            self.assertEqual(r1.json()["dispatched_count"], 2)
            self.assertEqual(WABADispatchLog.objects.filter(event_type=WABADispatchLog.EVENT_LEDGER).count(), 2)

            r2 = api.post(
                f"/api/v1/waba/invoices/{pos_inv.id}/photo/",
                {
                    "image": [
                        SimpleUploadedFile("i1.png", TINY_PNG, content_type="image/png"),
                        SimpleUploadedFile("i2.png", TINY_PNG, content_type="image/png"),
                    ]
                },
                format="multipart",
            )
            self.assertEqual(r2.status_code, 201)
            self.assertEqual(r2.json()["pages"], 2)
            self.assertEqual(r2.json()["dispatched_count"], 2)
            self.assertEqual(WABADispatchLog.objects.filter(event_type=WABADispatchLog.EVENT_POS_INVOICE).count(), 2)

    def test_select_latest_ledger_rows_dynamic_day_and_watermark(self):
        from datetime import datetime, timezone as dt_tz
        from backend.waba.renderer import _chunk, _select_latest_ledger_rows

        def mk_row(idx: int, day: str, hour: int, minute: int = 0):
            dt = datetime(2026, 12, int(day.split("/")[0]), hour, minute, tzinfo=dt_tz.utc)
            return {"idx": idx, "short_date": day, "created_at": dt, "event_dt": dt}

        # 1) Same-day entries split across a 15-row page break (lines 283..286):
        #    even with > 3 entries on the same day, NONE are dropped.
        rows = [mk_row(i, "22/12/2026", 10, i % 60) for i in range(1, 13)]
        rows += [
            mk_row(13, "25/12/2026", 8, 31),   # 5,390
            mk_row(14, "25/12/2026", 8, 38),   # 1,660
            mk_row(15, "25/12/2026", 10, 20),  # -1,560 (RP, filled page 1)
            mk_row(16, "25/12/2026", 10, 33),  # 24,300 (spilled to page 2)
        ]
        chunks = _chunk(rows, 15)
        picked = _select_latest_ledger_rows(rows, chunks[-1])
        self.assertEqual([r["idx"] for r in picked], list(range(2, 17)))

        # 2) Busy single day with 8 entries split across page break (6 on prev, 2 on new):
        #    all 8 are included dynamically within the 15-row minimum window.
        busy_rows = [mk_row(i, "24/12/2026", 9, i) for i in range(1, 10)]
        busy_rows += [mk_row(i, "25/12/2026", 10, i) for i in range(10, 18)]
        busy_chunks = _chunk(busy_rows, 15)
        self.assertEqual(len(busy_chunks[-1]), 2)
        busy_picked = _select_latest_ledger_rows(busy_rows, busy_chunks[-1])
        self.assertEqual([r["idx"] for r in busy_picked], list(range(3, 18)))

        # 3) Multi-day gap since last dispatched snapshot: unsent entry from 24/12 is kept too.
        gap_rows = [mk_row(i, "23/12/2026", 9, i) for i in range(1, 15)]
        gap_rows.append(mk_row(15, "24/12/2026", 11, 0))  # created after last snapshot
        gap_rows.append(mk_row(16, "25/12/2026", 12, 0))  # spilled to next page
        last_sent = datetime(2026, 12, 23, 18, 0, tzinfo=dt_tz.utc)
        gap_chunks = _chunk(gap_rows, 15)
        gap_picked = _select_latest_ledger_rows(gap_rows, gap_chunks[-1], last_sent_at=last_sent)
        self.assertEqual([r["idx"] for r in gap_picked], list(range(2, 17)))

        # 4) Always includes at least the last 15 rows even when a new page just started.
        full_rows = [mk_row(i, "24/12/2026", 9, i) for i in range(1, 20)]
        full_rows.append(mk_row(20, "25/12/2026", 12, 0))
        full_chunks = _chunk(full_rows, 15)
        full_picked = _select_latest_ledger_rows(full_rows, full_chunks[-1])
        self.assertEqual([r["idx"] for r in full_picked], list(range(6, 21)))

    def test_credit_ledger_caption_uses_advance_when_negative(self):
        from backend.waba.services import dispatch_credit_ledger_images

        cust = Customer.objects.create(name="ADV CAPTION TEST", phone="9876502222", is_active=True)
        cc = CreditCustomer.objects.create(name="ADV CAPTION TEST", linked_customer=cust, is_active=True)
        grp = WABAGroup.objects.create(
            name="ADV LEDGER GRP",
            tag="credit_invoice",
            group_jid="120363777777777777@g.us",
        )
        CustomerWABAGroup.objects.create(
            customer=cust, waba_group=grp, tag="credit_invoice", notify_on_invoice=True, is_active=True
        )

        # Negative balance -> *ADVANCE-<amount>*
        cc.balance = Decimal("-500.00")
        logs_adv = dispatch_credit_ledger_images(
            cc, pages=[TINY_PNG], waba_group_id=grp.id, dry_run=True
        )
        self.assertEqual(len(logs_adv), 1)
        self.assertEqual(logs_adv[0].message_text, "*ADVANCE-500*")

        # Positive balance -> *BAL-<amount>*
        cc.balance = Decimal("250.50")
        logs_bal = dispatch_credit_ledger_images(
            cc, pages=[TINY_PNG], waba_group_id=grp.id, dry_run=True
        )
        self.assertEqual(len(logs_bal), 1)
        self.assertEqual(logs_bal[0].message_text, "*BAL-250.50*")

    def test_pending_replacement_auto_dispatch_routes_to_mt_group(self):
        from unittest.mock import patch
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient
        from backend.locations.models import Store
        from backend.pos.models import Invoice
        from backend.waba.models import WABAConfig

        User = get_user_model()
        user = User.objects.create_user(username="waba_repl_test", password="pw")
        store = Store.objects.create(name="Wholesale", shop_type="wholesale")
        cust = Customer.objects.create(name="Repl Party", phone="9811122334")
        grp = WABAGroup.objects.create(
            name="MT Pending Group",
            tag="mt_group",
            group_jid="120363888888888888@g.us",
        )
        CustomerWABAGroup.objects.create(
            customer=cust, waba_group=grp, tag="mt_group", is_active=True
        )
        cfg = WABAConfig.get_manish_traders_config()
        cfg.is_enabled = True
        cfg.rules = {**(cfg.rules or {}), "replacement_pos_enabled": True}
        cfg.save()
        inv = Invoice.objects.create(
            invoice_number="INV-REPL-PEND-1",
            store=store,
            customer=cust,
            status="draft",
            invoice_type="pending",
            is_replacement_return=True,
            replacement_mode="pending",
            created_by=user,
        )

        client = APIClient()
        client.force_authenticate(user=user)
        with patch("backend.waba.renderer.render_pos_invoice_pngs", return_value=[TINY_PNG]):
            resp = client.post(
                f"/api/v1/waba/invoices/{inv.id}/auto-dispatch/",
                {"dry_run": True},
                format="json",
            )
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["mode"], "pending_mt_group")
        self.assertEqual(resp.data["dispatched_count"], 1)

    def test_attendance_signal_skips_stale_past_day_checkout_but_allows_recent(self):
        from datetime import timedelta
        from backend.waba.signals import _is_recent_attendance_event

        now = timezone.now()
        today = timezone.localdate(now)
        yesterday = today - timedelta(days=1)
        two_days_ago = today - timedelta(days=2)

        # Live punch today -> allowed
        self.assertTrue(_is_recent_attendance_event(today, now - timedelta(minutes=5)))
        # Overnight checkout within 3h grace window -> allowed
        self.assertTrue(_is_recent_attendance_event(yesterday, now - timedelta(hours=1)))
        # Yesterday's checkout backfilled/edited next afternoon (14h later) -> blocked
        self.assertFalse(_is_recent_attendance_event(yesterday, now - timedelta(hours=14)))
        # Older than yesterday even with recent timestamp -> blocked
        self.assertFalse(_is_recent_attendance_event(two_days_ago, now - timedelta(minutes=10)))
        # Manual PRESENT without timestamp: allowed only for today, skipped for past dates
        self.assertTrue(_is_recent_attendance_event(today, None))
        self.assertFalse(_is_recent_attendance_event(yesterday, None))

        emp = Employee.objects.create(
            name="SAMEER TEST",
            mobile="9876540008",
            date_of_joining=two_days_ago,
            monthly_salary=Decimal("12000.00"),
            status=Employee.STATUS_ACTIVE,
        )
        with patch("backend.waba.signals.notify_attendance_event") as mock_notify:
            with self.captureOnCommitCallbacks(execute=True):
                att = Attendance.objects.create(
                    employee=emp,
                    date=yesterday,
                    status=Attendance.STATUS_PRESENT,
                    check_in_time=now - timedelta(hours=22),
                )
            mock_notify.assert_not_called()

            # Backfilling yesterday's checkout 14 hours late must NOT fire WhatsApp
            with self.captureOnCommitCallbacks(execute=True):
                att.check_out_time = now - timedelta(hours=14)
                att.save()
            mock_notify.assert_not_called()

            # Today's live check-in & check-out MUST fire WhatsApp
            with self.captureOnCommitCallbacks(execute=True):
                att_today = Attendance.objects.create(
                    employee=emp,
                    date=today,
                    status=Attendance.STATUS_PRESENT,
                    check_in_time=now - timedelta(minutes=2),
                )
            self.assertEqual(mock_notify.call_count, 1)
            self.assertEqual(mock_notify.call_args.kwargs["event_type"], "checkin")

            with self.captureOnCommitCallbacks(execute=True):
                att_today.check_out_time = now
                att_today.save()
            self.assertEqual(mock_notify.call_count, 2)
            self.assertEqual(mock_notify.call_args.kwargs["event_type"], "checkout")
