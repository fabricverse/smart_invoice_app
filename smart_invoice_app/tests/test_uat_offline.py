"""T20A offline transactions and T21A upload of offline transactions."""

import frappe
from frappe.tests.utils import FrappeTestCase

from smart_invoice_app.tests import utils as u


class TestUATOffline(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.flags.in_test = True
        u.ensure_company_defaults()
        u.make_customer()
        cls.item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))

    def tearDown(self):
        u.mock_mode("normal")

    def test_offline_sale_is_saved_and_uploaded_later(self):
        u.mock_mode("down")
        first = u.make_sales_invoice([(self.item, 1, 116)])
        second = u.make_sales_invoice([(self.item, 2, 116)])

        for si in (first, second):
            # T20A: the sale is saved in ERPNext even though the VSDC is unreachable
            self.assertEqual(si.docstatus, 1)
            syncs = u.sync_requests_for(si)
            self.assertEqual(syncs[-1].status, "Connection Error")
            self.assertFalse(si.custom_receipt_no)
            self.assertEqual(si.custom_sync_status, "Retrying")

        # Still offline: the retry job leaves everything queued
        from smart_invoice_api.sync import sync_failed_requests

        sync_failed_requests()
        self.assertEqual(u.sync_requests_for(first)[-1].status, "Connection Error")

        # T21A: once the VSDC is back the queued sales are sent, oldest first
        u.mock_mode("normal")
        sync_failed_requests()
        first.reload()
        second.reload()
        self.assertTrue(first.custom_receipt_no, "first offline sale was not uploaded")
        self.assertTrue(second.custom_receipt_no, "second offline sale was not uploaded")
        self.assertLess(int(first.custom_receipt_no), int(second.custom_receipt_no))
        self.assertTrue(first.invoice_qr_code)

    def test_pending_notice_on_print(self):
        u.mock_mode("down")
        si = u.make_sales_invoice([(self.item, 1, 116)])
        html = frappe.get_print("Sales Invoice", si.name, print_format="Smart Invoice")
        self.assertIn("SMART INVOICE PENDING", html)
