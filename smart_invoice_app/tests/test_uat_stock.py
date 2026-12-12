"""T17A save stock item, T18A save stock master, T05B stock adjustment, T13A stock part of a sale."""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import nowdate

from smart_invoice_app.tests import utils as u
from smart_invoice_app.tests.bootstrap import ABBR, COMPANY

WAREHOUSE = f"Stores - {ABBR}"


def stock_entry(purpose, item, qty, rate=50):
    u.select_branch("000")
    row = {"item_code": item, "qty": qty, "basic_rate": rate}
    if purpose == "Material Receipt":
        row["t_warehouse"] = WAREHOUSE
    else:
        row["s_warehouse"] = WAREHOUSE
    se = frappe.get_doc({
        "doctype": "Stock Entry", "company": COMPANY, "stock_entry_type": purpose,
        "purpose": purpose, "posting_date": nowdate(), "items": [row],
    })
    se.insert(ignore_permissions=True)
    se.submit()
    frappe.db.commit()
    return se


def balance(item):
    return frappe.db.get_value("Bin", {"item_code": item, "warehouse": WAREHOUSE}, "actual_qty") or 0


class TestUATStock(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.flags.in_test = True
        u.ensure_company_defaults()
        u.select_branch("000")
        u.make_customer()
        cls.item = u.make_item("UAT-STOCK-A", u.tax_template("Standard Rated(16%)"), is_stock=1)

    def last(self, endpoint):
        sent = [r for r in u.mock_requests(endpoint) if any(
            i.get("itemCd") == self.item or i.get("itemCd", "").endswith(self.item)
            for i in (r["request"].get("itemList") or r["request"].get("stockItemList") or [])
        )] or u.mock_requests(endpoint)
        self.assertTrue(sent, f"nothing sent to {endpoint}")
        self.assertEqual(sent[-1]["response"]["resultCd"], "000", sent[-1]["response"])
        return sent[-1]["request"]

    def test_receipt_and_issue(self):
        """T05B adjustment in and out, each reported as stock item + stock master."""
        u.mock_reset()
        stock_entry("Material Receipt", self.item, 10)
        req = self.last("/stock/saveStockItems")
        self.assertEqual(req["sarTyCd"], "06")
        self.assertEqual(req["itemList"][0]["qty"], 10)
        master = self.last("/stockMaster/saveStockMaster")
        self.assertEqual(master["stockItemList"][0]["rsdQty"], balance(self.item), "T18A remaining quantity is wrong")

        u.mock_reset()
        stock_entry("Material Issue", self.item, 3)
        req = self.last("/stock/saveStockItems")
        self.assertEqual(req["sarTyCd"], "15")
        master = self.last("/stockMaster/saveStockMaster")
        self.assertEqual(master["stockItemList"][0]["rsdQty"], balance(self.item), "T18A remaining quantity is wrong")

    def test_sale_with_stock_update(self):
        """T13A verification 2: quantities adjust on both sides after a sale."""
        stock_entry("Material Receipt", self.item, 5)
        u.mock_reset()
        si = u.make_sales_invoice(
            [(self.item, 2, 116)], update_stock=1, set_warehouse=WAREHOUSE
        )
        self.assertTrue(si.custom_receipt_no)
        req = self.last("/stock/saveStockItems")
        self.assertEqual(req["sarTyCd"], "11")
        self.assertEqual(req["itemList"][0]["qty"], 2)
        master = self.last("/stockMaster/saveStockMaster")
        self.assertEqual(master["stockItemList"][0]["rsdQty"], balance(self.item))

    def test_branch_sale_reports_branch_stock(self):
        """Branches: a sale at branch 001 reports its stock movement and stock master for branch 001."""
        stock_entry("Material Receipt", self.item, 5)
        u.mock_reset()
        si = u.make_sales_invoice(
            [(self.item, 1, 116)], update_stock=1, set_warehouse=WAREHOUSE, bhf_id="001"
        )
        self.assertTrue(si.custom_receipt_no)
        self.assertEqual(self.last("/trnsSales/saveSales")["bhfId"], "001")
        self.assertEqual(self.last("/stock/saveStockItems")["bhfId"], "001")
        self.assertEqual(self.last("/stockMaster/saveStockMaster")["bhfId"], "001")
