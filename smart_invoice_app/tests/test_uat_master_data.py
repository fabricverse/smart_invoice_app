"""T03A branch customers, T06A branch users, T08A items, T10A item composition, T01B item fields."""

import random

import frappe
from frappe.tests.utils import FrappeTestCase

from smart_invoice_app.tests import utils as u


class TestUATMasterData(FrappeTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.flags.in_test = True
        u.ensure_company_defaults()
        u.select_branch("000")

    def test_save_branch_customer(self):
        """T03A"""
        u.mock_reset()
        tpin = str(random.randint(2000000000, 2999999999))
        u.make_customer(f"UAT Customer {tpin}", tpin=tpin, phone=f"09{random.randint(10000000, 99999999)}")
        sent = u.mock_requests("/branches/saveBrancheCustomers")
        self.assertTrue(sent, "customer was not sent to Smart Invoice")
        self.assertEqual(sent[-1]["request"]["custTpin"], tpin)
        self.assertEqual(sent[-1]["response"]["resultCd"], "000")

    def test_customer_requires_valid_tpin(self):
        """T02B: TPIN is mandatory"""
        with self.assertRaises(frappe.ValidationError):
            u.make_customer("UAT Bad TPIN", tpin="123", phone="0971238888")
        frappe.db.rollback()  # what a web request does when it raises
        self.assertFalse(frappe.db.exists("Customer", "UAT Bad TPIN"), "customer with invalid TPIN was saved")

    def test_save_item(self):
        """T08A and T01B: item sent with the fields ZRA requires"""
        u.mock_reset()
        code = u.make_item(f"UAT-MASTER-{frappe.generate_hash(length=6)}", u.tax_template("Standard Rated(16%)"))
        sent = u.mock_requests("/items/saveItem")
        self.assertTrue(sent, "item was not sent")
        req = sent[-1]["request"]
        self.assertEqual(sent[-1]["response"]["resultCd"], "000", sent[-1]["response"])
        self.assertEqual(req["vatCatCd"], "A")
        self.assertEqual(req["itemClsCd"], "50102518")
        self.assertEqual(req["orgnNatCd"], "ZM")
        self.assertEqual(req["itemCd"], frappe.db.get_value("Item", code, "custom_generated_item_code"))

    def test_item_codes_are_unique(self):
        a = u.make_item("UAT-UNIQUE-1", u.tax_template("Standard Rated(16%)"))
        b = u.make_item("UAT-UNIQUE-2", u.tax_template("Standard Rated(16%)"))
        codes = frappe.get_all("Item", filters={"name": ["in", [a, b]]}, pluck="custom_generated_item_code")
        self.assertEqual(len(set(codes)), 2, codes)

    def test_branch_user(self):
        """T06A"""
        if not frappe.db.exists("User", "cashier@example.com"):
            frappe.get_doc({"doctype": "User", "email": "cashier@example.com", "first_name": "UAT Cashier",
                            "send_welcome_email": 0}).insert(ignore_permissions=True)
        branch = frappe.get_doc("Branch", u.select_branch("000"))
        if "cashier@example.com" not in [r.user_id for r in branch.custom_branch_users]:
            branch.append("custom_branch_users", {"user_id": "cashier@example.com", "user_name": "UAT Cashier", "use_yn": 1})
            branch.save(ignore_permissions=True)
        u.mock_reset()
        from smart_invoice_app.app import update_smart_invoice_users

        branch.db_set("custom_previous_branch_users", "")
        update_smart_invoice_users(branch.name)
        sent = [r for r in u.mock_requests("/branches/saveBrancheUser") if r["request"]["userId"] == "cashier@example.com"]
        self.assertTrue(sent, "branch user was not sent")
        self.assertEqual(sent[-1]["request"]["useYn"], "Y")
        self.assertEqual(sent[-1]["response"]["resultCd"], "000")

    def test_item_composition(self):
        """T10A"""
        raw = u.make_item("UAT-RAW-FLOUR", u.tax_template("Standard Rated(16%)"), is_stock=1)
        finished = u.make_item("UAT-BREAD", u.tax_template("Standard Rated(16%)"), is_stock=1)
        u.mock_reset()
        bom = frappe.get_doc({
            "doctype": "BOM", "item": finished, "company": u.COMPANY, "quantity": 1,
            "items": [{"item_code": raw, "qty": 2, "rate": 10}],
        })
        bom.insert(ignore_permissions=True)
        bom.submit()
        sent = u.mock_requests("/items/saveItemComposition")
        self.assertTrue(sent, "composition was not sent")
        req = sent[-1]["request"]
        self.assertEqual(req["itemCd"], frappe.db.get_value("Item", finished, "custom_generated_item_code"))
        self.assertEqual(req["cpstItemCd"], frappe.db.get_value("Item", raw, "custom_generated_item_code"))
        self.assertEqual(req["cpstQty"], 2)
