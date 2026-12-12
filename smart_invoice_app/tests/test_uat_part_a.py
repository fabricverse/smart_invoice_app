"""Part A package checks that depend on this app: invoice numbering (1 to 3) and the VAT report (9, 14)."""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import nowdate

from smart_invoice_app.tests import utils as u


class TestUATPartA(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.flags.in_test = True
        u.ensure_company_defaults()
        u.select_branch("000")

    def test_invoice_numbers_unique_consecutive_and_locked(self):
        """Checks 1 to 3"""
        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        a = u.make_sales_invoice([(item, 1, 116)])
        b = u.make_sales_invoice([(item, 1, 116)])
        sent = {
            s.request["cisInvcNo"]
            for doc in (a, b)
            for s in u.sync_requests_for(doc)
            if s.endpoint == "/trnsSales/saveSales"
        }
        self.assertEqual(sent, {a.name, b.name}, "ZRA must receive the ERPNext invoice numbers")
        prefix_a, num_a = a.name[:-6], int(a.name[-6:])
        prefix_b, num_b = b.name[:-6], int(b.name[-6:])
        self.assertEqual(prefix_a, prefix_b)
        self.assertEqual(num_b, num_a + 1, "invoice numbers must be consecutive")

        # A submitted invoice can't be edited or deleted, and its number can't be renamed
        a.reload()
        a.customer_name = "Changed"
        self.assertRaises(frappe.ValidationError, a.save)
        self.assertRaises(frappe.ValidationError, frappe.delete_doc, "Sales Invoice", b.name)
        self.assertRaises(Exception, frappe.rename_doc, "Sales Invoice", b.name, b.name + "X")
        frappe.db.rollback()

    def test_vat_transaction_report(self):
        """Checks 9 and 14: the VAT transaction report lists submitted invoices with their tax"""
        from smart_invoice_app.smart_invoice_app.report.vat_transaction_report.vat_transaction_report import (
            execute,
        )

        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 2, 116)])
        columns, data = execute(frappe._dict(company=u.COMPANY, from_date=nowdate(), to_date=nowdate()))
        rows = [r for r in data if r.name == si.name]
        self.assertTrue(rows, "submitted invoice missing from the VAT transaction report")
        self.assertAlmostEqual(rows[0].tax_amount, 32, places=2)
        # Filters are passed as values, not pasted into SQL
        columns, data = execute(frappe._dict(company=u.COMPANY, customer="x' OR '1'='1"))
        self.assertEqual(data, [])
