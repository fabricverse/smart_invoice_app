"""Server-side helpers for the browser tests (tests/browser). Only usable on a site with
allow_tests set, by a System Manager, so they can't be called on a live site."""

import frappe

from smart_invoice_app.tests import utils as u


def _guard():
    if not frappe.conf.get("allow_tests"):
        frappe.throw("Browser test fixtures need allow_tests in site config")
    frappe.only_for("System Manager")


@frappe.whitelist()
def setup():
    _guard()
    u.ensure_company_defaults()
    customer = u.make_customer()
    item = u.make_item("UAT-BROWSER-A", u.tax_template("Standard Rated(16%)"))
    u.mock_mode("normal")
    return {"company": u.COMPANY, "customer": customer, "item": item}


@frappe.whitelist()
def mock(mode="normal"):
    _guard()
    if mode == "reset":
        u.mock_reset()
    else:
        u.mock_mode(mode)
    return mode


@frappe.whitelist()
def mock_requests(endpoint=None):
    _guard()
    return u.mock_requests(endpoint)


@frappe.whitelist()
def resend_queued():
    """What the 5-minute scheduler job does once the VSDC is back."""
    _guard()
    from smart_invoice_api.sync import sync_failed_requests

    frappe.flags.in_test = True  # run the syncs inline instead of on a worker
    sync_failed_requests()
    return True
