"""T14A get purchases, T15A save purchases from Smart Invoice, T16A purchases from non-Smart Invoice suppliers."""

import frappe
from frappe.tests.utils import FrappeTestCase

from smart_invoice_app.tests import utils as u


class TestUATPurchases(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.flags.in_test = True
        u.ensure_company_defaults()
        u.select_branch("000")

    def test_get_and_accept_purchases_from_smart_invoice(self):
        """T14A then T15A, using the purchases fixture in the mock VSDC (restricted flow)."""
        from smart_invoice_app.app import get_purchase_invoices

        # Start clean so the test also passes when re-run on the same site
        for name in frappe.get_all("Purchase Invoice", filters={"bill_no": "101"}, pluck="name"):
            doc = frappe.get_doc("Purchase Invoice", name)
            if doc.docstatus == 1:
                doc.flags.ignore_links = True
                doc.cancel()
            frappe.delete_doc("Purchase Invoice", name, force=True, ignore_permissions=True)
        frappe.db.commit()
        get_purchase_invoices()
        names = frappe.get_all(
            "Purchase Invoice", filters={"bill_no": "101", "custom_downloaded": 1}, pluck="name"
        )
        self.assertTrue(names, "T14A: no purchase invoice was created from the ZRA purchase list")
        pi = frappe.get_doc("Purchase Invoice", names[0])
        self.assertAlmostEqual(pi.grand_total, 1000, places=2)
        self.assertEqual(pi.docstatus, 1)

        # Downloading again must not duplicate it
        get_purchase_invoices()
        self.assertEqual(
            len(frappe.get_all("Purchase Invoice", filters={"bill_no": "101", "custom_downloaded": 1})), len(names)
        )

        # T15A: the user accepts it, which reports it to ZRA
        u.mock_reset()
        pi.custom_invoice_status = "Approved"
        pi.save()
        frappe.db.commit()
        sent = u.mock_requests("/trnsPurchase/savePurchase")
        self.assertTrue(sent, "T15A: accepting the purchase did not send savePurchase")
        self.assertEqual(sent[-1]["request"]["pchsSttsCd"], "02")
        self.assertEqual(sent[-1]["response"]["resultCd"], "000")

    def test_purchase_from_non_smart_invoice_supplier(self):
        """T16A"""
        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        u.mock_reset()
        pi = u.make_purchase_invoice([(item, 3, 116)])
        sync = [s for s in u.sync_requests_for(pi) if s.endpoint == "/trnsPurchase/savePurchase"]
        self.assertTrue(sync, "no savePurchase request")
        self.assertEqual(sync[-1].response.get("resultCd"), "000", sync[-1].response)
        req = sync[-1].request
        self.assertEqual(req["spplrTpin"], "3000000001")
        self.assertAlmostEqual(req["totAmt"], 348, places=2)

    def test_purchase_needs_accept_or_reject(self):
        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        with self.assertRaises(frappe.ValidationError):
            u.make_purchase_invoice([(item, 1, 116)], status="")
