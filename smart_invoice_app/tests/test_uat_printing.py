"""T11B display and printing, Part A 4 and 15 (tax invoice, credit note and debit note contents)."""

import re

import frappe
from frappe.tests.utils import FrappeTestCase

from smart_invoice_app.tests import utils as u


def render(doc):
    html = frappe.get_print(doc.doctype, doc.name, print_format="Smart Invoice", doc=doc)
    return re.sub(r"\s+", " ", html)


class TestUATPrinting(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.flags.in_test = True
        u.ensure_company_defaults()
        u.select_branch("000")

    def test_tax_invoice(self):
        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 2, 116)])
        html = render(si)
        self.assertIn("TAX INVOICE", html)
        for label, value in [
            ("SDCID", si.custom_sdc_id),
            ("receipt", si.custom_smart_invoice_id),
            ("internal data", si.custom_internal_data),
            ("signature", si.custom_fiscal_signature),
            ("company TPIN", si.company_tax_id),
            ("customer TPIN", si.tax_id),
        ]:
            self.assertTrue(value, f"{label} is empty on the invoice")
            self.assertIn(str(value), html, f"{label} is not printed")
        self.assertIn("<img", html, "QR code is not printed")
        self.assertNotIn("SMART INVOICE PENDING", html)
        # Tax summary row: category name, code, rate, taxable amount (232 / 1.16 = 200) and tax (32)
        self.assertRegex(
            html,
            r"<strong>Standard Rated\(16%\)</strong> <small[^>]*> \u2013 A</small> </td> "
            r"<td[^>]*>16%</td> <td[^>]*>[^<]*200\.00</td> <td[^>]*>[^<]*32\.00</td>",
            "tax summary row is wrong",
        )

    def test_credit_note(self):
        from erpnext.controllers.sales_and_purchase_return import make_return_doc

        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 2, 116)])
        cn = make_return_doc("Sales Invoice", si.name)
        cn.items[0].qty = -1
        cn.custom_refund_reason = frappe.db.get_value("Code", {"cd_cls": "32", "cd": "05"}, "name")
        cn.calculate_taxes_and_totals()
        cn.insert()
        cn.submit()
        html = render(cn.reload())
        self.assertIn("TAX CREDIT NOTE", html)
        self.assertIn(si.name, html, "original invoice is not printed")
        self.assertIn("Returned goods", html, "credit note reason is not printed")

    def test_debit_note(self):
        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 2, 116)])
        dn = u.make_sales_invoice(
            [(item, 1, 116)], customer=si.customer, is_debit_note=1, return_against=si.name,
            custom_debit_note_reason=frappe.db.get_value("Code", {"cd_cls": "67", "cd": "02"}, "name"),
        )
        html = render(dn)
        self.assertIn("DEBIT NOTE", html)
        self.assertNotIn("TAX INVOICE", html)
        self.assertIn(si.name, html, "original invoice is not printed")
        self.assertIn("Wrong invoice amount", html, "debit note reason is not printed")

    def test_foreign_currency_shows_rate(self):
        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 1, 116)], submit=False, currency="USD", conversion_rate=25.5)
        si.submit()
        html = render(si.reload())
        self.assertIn("Exchange Rate", html)
        self.assertIn("25.5", html)

    def test_reprint_is_marked_copy(self):
        """Part A check 7 / T11B: the first print is ORIGINAL, later prints and PDF downloads say COPY."""
        from frappe.www.printview import get_html_and_style

        def preview(doc):
            return get_html_and_style(doc.as_json(), print_format="Smart Invoice")["html"]

        item = u.make_item("UAT-VAT-A", u.tax_template("Standard Rated(16%)"))
        si = u.make_sales_invoice([(item, 1, 116)])
        # The desk print preview does not count as printing
        self.assertIn("ORIGINAL TAX INVOICE", preview(si))
        self.assertIn("ORIGINAL TAX INVOICE", preview(si))
        # First real print (Print button, PDF download or email all render the print view)
        self.assertIn("ORIGINAL TAX INVOICE", render(si))
        self.assertIn("COPY OF TAX INVOICE", render(si))
        self.assertIn("COPY OF TAX INVOICE", preview(si))
