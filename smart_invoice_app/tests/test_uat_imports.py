"""T11A get import items, T12A approve/reject import items, T04B import management (stock in).

ASYCUDA is a restricted flow on the real sandbox (ZRA has to load each import), so these run
against the mock VSDC's import fixture only.
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from smart_invoice_app.tests import utils as u

TASK = "2239078"


def clear_imports():
    for name in frappe.get_all("ASYCUDA Verification", pluck="name"):
        frappe.delete_doc("ASYCUDA Verification", name, force=True, ignore_permissions=True)
    frappe.db.commit()


def fetch_imports():
    from smart_invoice_app.smart_invoice_app.doctype.asycuda_verification.asycuda_verification import (
        get_import_items,
    )

    get_import_items()
    names = frappe.get_all(
        "ASYCUDA Items", filters={"task_code": TASK, "parenttype": "ASYCUDA Verification"}, pluck="parent"
    )
    return frappe.get_doc("ASYCUDA Verification", names[0]) if names else None


class TestUATImports(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.flags.in_test = True
        u.ensure_company_defaults()
        u.select_branch("000")

    def setUp(self):
        u.mock_reset()
        clear_imports()

    def test_get_import_items(self):
        """T11A: the imports the CIS saves match what Smart Invoice returned."""
        doc = fetch_imports()
        self.assertIsNotNone(doc, "T11A: no ASYCUDA Verification was created from selectImportItems")
        self.assertTrue(u.mock_requests("/imports/selectImportItems"))
        row = doc.items[0]
        self.assertEqual(row.item_name, "Mock Imported Rice")
        self.assertEqual(row.hs_code, "1006300000")
        self.assertEqual(int(row.item_sequence), 1)
        self.assertEqual(row.qty, 100)
        self.assertEqual(row.amount, 500)
        self.assertEqual(row.status_code, "New")
        self.assertEqual(doc.currency, "USD")
        self.assertEqual(doc.branch_code, "000", "the import must keep the branch it came from")
        self.assertEqual(doc.tpin, u.settings().tpin)

        # Fetching again must not duplicate it
        fetch_imports()
        self.assertEqual(frappe.db.count("ASYCUDA Items", {"task_code": TASK}), 1)

    def _decide(self, accepted):
        doc = fetch_imports()
        row = doc.items[0]
        row.accepted = accepted
        row.item_class = "50102518"
        u.mock_reset()
        # In production the sync job runs after this save commits; keep that order here,
        # otherwise the save would overwrite the status the sync callback writes.
        frappe.flags.sync_after_commit = True
        try:
            doc.save()
            frappe.db.commit()
        finally:
            frappe.flags.sync_after_commit = False
        sent = u.mock_requests("/imports/updateImportItems")
        self.assertTrue(sent, "T12A: saving the decision did not send updateImportItems")
        self.assertEqual(sent[-1]["response"]["resultCd"], "000", sent[-1]["response"])
        req = sent[-1]["request"]
        self.assertEqual(req["taskCd"], TASK)
        self.assertEqual(req["bhfId"], "000")
        self.assertEqual(req["dclDe"], "20261201")
        return frappe.get_doc("ASYCUDA Verification", doc.name), req

    def test_approve_import_item(self):
        """T12A approve, then T04B: the approved import is received into stock."""
        doc, req = self._decide("Yes")
        self.assertEqual(req["importItemList"][0]["imptItemSttsCd"], "3")
        self.assertEqual(doc.items[0].status_code, "Accepted", "T12A: status not updated after ZRA accepted it")

        # Saving again must not re-send an item that is already decided
        u.mock_reset()
        doc.save()
        self.assertFalse(u.mock_requests("/imports/updateImportItems"))

        # T04B: receive the approved import into stock
        supplier = u.make_supplier("UAT Import Supplier", tpin="3000000002")
        u.mock_reset()
        pr_name = doc.create_purchase_receipt(supplier)
        pr = frappe.get_doc("Purchase Receipt", pr_name)
        if pr.docstatus == 0:
            pr.submit()
        frappe.db.commit()
        item_code = pr.items[0].item_code
        qty = frappe.db.get_value(
            "Stock Ledger Entry", {"voucher_no": pr.name, "is_cancelled": 0}, "sum(actual_qty)"
        )
        self.assertEqual(qty, 100, "T04B: the import quantity was not added to stock")
        stock = u.mock_requests("/stock/saveStockItems")
        self.assertTrue(stock, "T04B: receiving the import did not report stock to ZRA")
        self.assertEqual(stock[-1]["request"]["sarTyCd"], "01", "imports are stock-in type 01")
        self.assertEqual(stock[-1]["response"]["resultCd"], "000", stock[-1]["response"])
        self.assertTrue(u.mock_requests("/stockMaster/saveStockMaster"), "T04B: stock master not updated")
        self.assertEqual(frappe.db.get_value("ASYCUDA Items", doc.items[0].name, "purchase_receipt"), pr.name)
        self.assertTrue(item_code)

    def test_reject_import_item(self):
        """T12A reject"""
        doc, req = self._decide("No")
        self.assertEqual(req["importItemList"][0]["imptItemSttsCd"], "4")
        self.assertEqual(doc.items[0].status_code, "Rejected")
        self.assertFalse(doc.get_purchase_items(), "a rejected import must not be offered for stock-in")
