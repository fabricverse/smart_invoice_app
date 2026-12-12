"""Shared helpers for UAT tests. Assumes bootstrap.run() has been applied to the site."""

import json
import unittest

import frappe
import requests
from frappe.utils import nowdate

from smart_invoice_app.tests.bootstrap import ABBR, COMPANY

CUSTOMER_TPIN = "2000000001"


class UATTestCase(unittest.TestCase):
    """Base for the UAT tests on Frappe v15 and v16.

    FrappeTestCase makes the v16 runner preload ERPNext's own test records, which fail
    here because this app makes fields such as Supplier TPIN mandatory. These tests
    build their own data, so a plain TestCase with the site connection is enough.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        frappe.set_user("Administrator")
        frappe.flags.in_test = True

    @classmethod
    def tearDownClass(cls):
        frappe.db.rollback()
        super().tearDownClass()


def settings():
    return frappe.get_doc("Smart Invoice Settings", COMPANY)


def mock_url(path):
    return settings().base_url.rstrip("/") + path


def mock_reset():
    requests.get(mock_url("/__mock/reset"), timeout=5)


def mock_requests(endpoint=None):
    data = requests.get(mock_url("/__mock/requests"), timeout=5).json()
    return [r for r in data if not endpoint or r["endpoint"] == endpoint]


def mock_mode(mode):
    requests.get(mock_url(f"/__mock/mode?set={mode}"), timeout=5)


def select_branch(bhf_id="000", user="Administrator"):
    """Same cache keys the branch picker in the desk UI writes."""
    branch = frappe.get_all(
        "Branch",
        filters={"custom_bhf_id": bhf_id, "custom_company": COMPANY},
        fields=["name", "custom_bhf_id", "custom_tpin", "custom_company"],
    )[0]
    key = f"session_branch:{user}"
    frappe.cache.hset(key, "branch_code", branch.custom_bhf_id)
    frappe.cache.hset(key, "branch_doc_name", branch.name)
    frappe.cache.hset(key, "tpin", branch.custom_tpin)
    frappe.cache.hset(key, "company", branch.custom_company)
    return branch.name


def ensure_company_defaults():
    s = settings()
    changed = False
    defaults = {
        "default_uom": "Pieces/item [Number]",
        "default_packing_unit": "Net",
        "default_item_class": "50102518",
        "default_item_tax": f"Standard Rated(16%) - {ABBR}",
    }
    for field, value in defaults.items():
        if s.get(field) != value:
            s.set(field, value)
            changed = True
    if changed:
        s.save(ignore_permissions=True)
        frappe.db.commit()


def tax_template(name):
    return f"{name} - {ABBR}"


def make_customer(name="UAT Customer Ltd", tpin=CUSTOMER_TPIN, country="Zambia", phone="0971234567"):
    if frappe.db.exists("Customer", name):
        return name
    frappe.get_doc({
        "doctype": "Customer", "customer_name": name, "tax_id": tpin, "customer_type": "Company", "customer_group": "Commercial", "territory": "All Territories",
        "address_line1": "Plot 1 Cairo Road", "city": "Lusaka", "country": country,
        "mobile_no": phone, "email_id": "customer@example.com",
    }).insert(ignore_permissions=True)
    frappe.db.commit()
    return name


INDUSTRY_TAX_TYPE = {
    "A": "VAT", "B": "VAT", "RVAT": "VAT", "C1": "Zero Rated (VAT)", "C2": "Zero Rated (VAT)",
    "C3": "Zero Rated (VAT)", "D": "Zero Rated (VAT)", "E": "Zero Rated (VAT)", "TOT": "TOT",
    "TL": "Tourism Levy", "F": "Tourism Levy", "IPL1": "Insurance Premium Levy",
    "IPL2": "Insurance Premium Levy", "ECM": "Excise Duty", "EXEEG": "Excise Duty",
}


def ensure_item_group(name="Products", item_type="2"):
    code = frappe.db.get_value("Code", {"cd_cls": "24", "cd": item_type}, "name")
    if frappe.db.get_value("Item Group", name, "custom_item_ty") != code:
        doc = frappe.get_doc("Item Group", name)
        doc.custom_item_ty = code
        doc.save(ignore_permissions=True)
        frappe.db.commit()
    return name


def make_item(code, template=None, is_stock=0, rate=100, item_class="50102518"):
    if not frappe.db.exists("Item", code):
        ensure_item_group()
        doc = frappe.get_doc({
            "doctype": "Item", "item_code": code, "item_name": code, "item_group": "Products",
            "stock_uom": "Pieces/item [Number]", "is_stock_item": is_stock,
            "custom_item_cls": item_class, "custom_pkg_unit": "Net",
            "valuation_rate": rate / 2, "standard_rate": rate, "country_of_origin": "Zambia",
            "custom_industry_tax_type": INDUSTRY_TAX_TYPE.get(
                frappe.db.get_value("Item Tax Template", template, "custom_code") if template else "A", "VAT"
            ),
            "taxes": [{"item_tax_template": template}] if template else [],
        })
        doc.insert(ignore_permissions=True)
        frappe.db.commit()
    return code


def make_sales_invoice(items, customer=None, submit=True, **kwargs):
    """items: list of (item_code, qty, rate[, item_tax_template])"""
    branch = select_branch(kwargs.pop("bhf_id", "000"))
    rows = []
    for row in items:
        code, qty, rate = row[:3]
        line = {"item_code": code, "qty": qty, "rate": rate}
        if len(row) > 3 and row[3]:
            line["item_tax_template"] = row[3]
        rows.append(line)
    si = frappe.get_doc({
        "doctype": "Sales Invoice", "company": COMPANY, "customer": customer or make_customer(),
        "posting_date": nowdate(), "due_date": nowdate(), "custom_branch": branch,
        "items": rows, **kwargs,
    })
    si.set_missing_values()
    for tax in si.get("taxes"):
        tax.included_in_print_rate = 1  # what the client script enforces in the UI
    si.calculate_taxes_and_totals()
    si.insert(ignore_permissions=True)
    if submit:
        si.submit()
    frappe.db.commit()
    return frappe.get_doc("Sales Invoice", si.name)


def sync_requests_for(doc):
    rows = frappe.get_all(
        "Sync Request",
        filters={"type": doc.doctype, "entry": doc.name},
        fields=["name", "endpoint", "status", "request", "response", "function"],
        order_by="creation asc",
    )
    for r in rows:
        r.request = json.loads(r.request or "{}")
        r.response = json.loads(r.response or "{}")
    return rows


def make_supplier(name="UAT Supplier Ltd", tpin="3000000001"):
    if frappe.db.exists("Supplier", name):
        return name
    frappe.get_doc({
        "doctype": "Supplier", "supplier_name": name, "tax_id": tpin, "supplier_group": "Local",
        "supplier_type": "Company", "custom_supplier_branch_id": "000",
    }).insert(ignore_permissions=True)
    frappe.db.commit()
    return name


def make_purchase_invoice(items, supplier=None, status="Approved", submit=True, **kwargs):
    branch = select_branch(kwargs.pop("bhf_id", "000"))
    pi = frappe.get_doc({
        "doctype": "Purchase Invoice", "company": COMPANY, "supplier": supplier or make_supplier(),
        "posting_date": nowdate(), "bill_no": kwargs.pop("bill_no", frappe.generate_hash(length=8)),
        "custom_branch": branch, "custom_invoice_status": status,
        "items": [{"item_code": c, "qty": q, "rate": r} for c, q, r in items], **kwargs,
    })
    pi.set_missing_values()
    pi.insert(ignore_permissions=True)
    if submit:
        pi.submit()
    frappe.db.commit()
    return frappe.get_doc("Purchase Invoice", pi.name)
