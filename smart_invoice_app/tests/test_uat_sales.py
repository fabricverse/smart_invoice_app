"""T13A Save Sales, T06B normal sale, T07B LPO, T08B export, by tax code.

Run against the mock VSDC (strict arithmetic checks) or the sandbox:
    bench --site dev.localhost run-tests --module smart_invoice_app.tests.test_uat_sales
"""

import frappe
from frappe.tests.utils import FrappeTestCase

from smart_invoice_app.tests import utils as u

# (ZRA code, Item Tax Template title, expected VAT rate %)
VAT_CASES = [
    ("A", "Standard Rated(16%)", 16),
    ("B", "Minimum Taxable Value (MTV-16%)", 16),
    ("C3", "Zero-rated by nature", 0),
    ("D", "Exempt", 0),
    ("E", "Disbursement", 0),
    ("RVAT", "Reverse VAT", 16),
]
OTHER_CASES = [
    ("TOT", "TOT"),
    ("TL", "Tourism Levy"),
    ("IPL1", "Insurance Premium Levy"),
    ("IPL2", "Re-insurance"),
    ("ECM", "Excise on Coal"),
    ("EXEEG", "Excise Electricity"),
]


class TestUATSales(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.flags.in_test = True
        u.ensure_company_defaults()
        u.select_branch("000")
        u.make_customer()

    def assert_synced(self, si):
        syncs = [s for s in u.sync_requests_for(si) if s.endpoint == "/trnsSales/saveSales"]
        self.assertTrue(syncs, f"{si.name}: no saveSales request was sent")
        last = syncs[-1]
        self.assertEqual(
            last.response.get("resultCd"), "000",
            f"{si.name}: VSDC answered {last.response.get('resultCd')}: {last.response.get('resultMsg')}",
        )
        si.reload()
        self.assertTrue(si.custom_receipt_no, f"{si.name}: no receipt number stored")
        self.assertTrue(si.custom_fiscal_signature, f"{si.name}: no fiscal signature stored")
        self.assertTrue(si.invoice_qr_code, f"{si.name}: no QR code stored")
        return last.request

    def test_cis_invoice_number_is_erpnext_name(self):
        """Part A 1-3: the number sent to ZRA must be the invoice's own name."""
        item = u.make_item("UAT-STD-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 1, 116)])
        request = self.assert_synced(si)
        self.assertEqual(request["cisInvcNo"], si.name)

    def test_vat_codes(self):
        for code, title, rate in VAT_CASES:
            with self.subTest(code=code):
                item = u.make_item(f"UAT-VAT-{code}", u.tax_template(title))
                si = u.make_sales_invoice([(item, 2, 116)])
                request = self.assert_synced(si)
                line = request["itemList"][0]
                self.assertEqual(line.get("vatCatCd"), code)
                expected_taxable = round(232 / (1 + rate / 100), 2)
                self.assertAlmostEqual(line["vatTaxblAmt"], expected_taxable, places=2)
                self.assertAlmostEqual(request["totAmt"], 232, places=2)

    def test_other_tax_codes(self):
        for code, title in OTHER_CASES:
            with self.subTest(code=code):
                item = u.make_item(f"UAT-TAX-{code}", u.tax_template(title))
                si = u.make_sales_invoice([(item, 1, 100)])
                request = self.assert_synced(si)
                self.assertAlmostEqual(request["totAmt"], 100, places=2)

    def test_mixed_codes_on_one_invoice(self):
        a = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        d = u.make_item("UAT-VAT-D", u.tax_template("Exempt"))
        tl = u.make_item("UAT-TAX-TL", u.tax_template("Tourism Levy"))
        si = u.make_sales_invoice([(a, 1, 116), (d, 1, 50), (tl, 1, 101.5)])
        request = self.assert_synced(si)
        self.assertAlmostEqual(request["totAmt"], 267.5, places=2)

    def test_item_discount_is_reported(self):
        """T11B 2.viii.b: discount rate and amount must reach ZRA."""
        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 1, 116)], submit=False)
        si.items[0].price_list_rate = 116
        si.items[0].discount_percentage = 10
        si.items[0].discount_amount = 11.6
        si.items[0].rate = 104.4
        si.calculate_taxes_and_totals()
        si.save()
        si.submit()
        request = self.assert_synced(si)
        line = si.items[0]
        self.assertGreater(
            request["itemList"][0]["dcAmt"], 0,
            f"discount amount not sent (invoice line: price_list_rate={line.price_list_rate}, "
            f"discount_percentage={line.discount_percentage}, discount_amount={line.discount_amount}, rate={line.rate})",
        )

    def test_lpo_sale_is_zero_rated(self):
        """T07B"""
        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 1, 100)], po_no="LPO-0001", custom_validate_lpo=1)
        request = self.assert_synced(si)
        self.assertEqual(request["lpoNumber"], "LPO-0001")
        self.assertEqual(request["itemList"][0]["vatCatCd"], "C2")
        self.assertAlmostEqual(request["totTaxAmt"], 0, places=2)

    def test_export_sale_is_zero_rated(self):
        """T08B"""
        customer = u.make_customer("UAT Export Customer", tpin="2000000002", country="South Africa", phone="0971234568")
        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 1, 100)], customer=customer)
        request = self.assert_synced(si)
        self.assertEqual(request["destnCountryCd"], "ZA")
        self.assertEqual(request["itemList"][0]["vatCatCd"], "C1")

    def test_credit_note(self):
        """T09B"""
        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 2, 116)])
        self.assert_synced(si)
        from erpnext.controllers.sales_and_purchase_return import make_return_doc

        cn = make_return_doc("Sales Invoice", si.name)
        cn.items[0].qty = -1
        cn.custom_refund_reason = frappe.db.get_value("Code", {"cd_cls": "32", "cd": "05"}, "name")
        cn.custom_refund_reason_code = "05"
        cn.calculate_taxes_and_totals()
        cn.insert()
        cn.submit()
        request = self.assert_synced(cn)
        self.assertEqual(request["rcptTyCd"], "R")
        self.assertEqual(str(request["orgInvcNo"]), str(si.reload().custom_receipt_no))

    def test_debit_note(self):
        """T10B: debit note against an issued invoice, with stock adjusted"""
        item = u.make_item("UAT-STOCK-DN", u.tax_template("Standard Rated(16%)"), is_stock=1)
        wh = frappe.db.get_value("Warehouse", {"company": u.COMPANY, "is_group": 0}, "name")
        se = frappe.get_doc(
            {
                "doctype": "Stock Entry",
                "stock_entry_type": "Material Receipt",
                "company": u.COMPANY,
                "items": [{"item_code": item, "qty": 20, "t_warehouse": wh, "basic_rate": 50}],
            }
        )
        se.insert()
        se.submit()
        si = u.make_sales_invoice([(item, 2, 116)], update_stock=1, set_warehouse=wh)
        self.assert_synced(si)

        dn = u.make_sales_invoice(
            [(item, 1, 116)], customer=si.customer, update_stock=1, set_warehouse=wh,
            is_debit_note=1, return_against=si.name,
            custom_debit_note_reason=frappe.db.get_value("Code", {"cd_cls": "67", "cd": "01"}, "name"),
        )
        request = self.assert_synced(dn)
        self.assertEqual(request["rcptTyCd"], "D")
        self.assertEqual(request["dbtRsnCd"], "01")
        self.assertEqual(str(request["orgInvcNo"]), str(si.reload().custom_receipt_no))
        self.assertEqual(request["salesSttsCd"], "02")
        self.assertTrue(dn.reload().custom_smart_invoice_id.startswith("DBN"))
        qty = frappe.db.get_value(
            "Stock Ledger Entry", {"voucher_no": dn.name, "is_cancelled": 0}, "sum(actual_qty)"
        )
        self.assertEqual(qty, -1, "T10B: stock not adjusted by the debit note")

    def test_debit_note_needs_reason(self):
        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 1, 116)])
        self.assertRaises(
            frappe.ValidationError, u.make_sales_invoice, [(item, 1, 116)], customer=si.customer,
            submit=False, is_debit_note=1, return_against=si.name,
        )
