"""Prepare a fresh site for Smart Invoice tests against a VSDC (mock or sandbox).

    bench --site dev.localhost execute smart_invoice_app.tests.bootstrap.run \
        --kwargs "{'base_url': 'http://localhost:8090', 'tpin': '1000000000'}"

Runs the same steps a user takes in the UI: setup wizard, Smart Invoice Settings,
VSDC initialisation, then Load Parameters (item classes > codes > branches > tax templates).
Sync Requests run synchronously here because frappe.flags.in_test is set.
"""

import frappe

COMPANY = "Smart Test Co"
ABBR = "STC"


def complete_setup_wizard():
    if frappe.db.get_single_value("System Settings", "setup_complete"):
        return
    from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

    setup_complete({
        "language": "English", "country": "Zambia", "timezone": "Africa/Lusaka", "currency": "ZMW",
        "full_name": "Test Admin", "email": "uat-admin@example.com", "password": "admin",
        "company_name": COMPANY, "company_abbr": ABBR, "chart_of_accounts": "Standard",
        "fy_start_date": "2026-01-01", "fy_end_date": "2026-12-31", "setup_demo": 0,
    })
    frappe.db.commit()


def ensure_environment(base_url):
    name = "Sandbox"
    if frappe.db.exists("Environment", name):
        frappe.db.set_value("Environment", name, "base_url", base_url)
    else:
        frappe.get_doc({"doctype": "Environment", "environment": name, "base_url": base_url}).insert(
            ignore_permissions=True
        )
    return name


def run(base_url="http://localhost:8090", tpin="1000000000", vsdc_serial="MOCK_VSDC"):
    frappe.flags.in_test = True
    frappe.set_user("Administrator")
    complete_setup_wizard()
    env = ensure_environment(base_url)

    if frappe.db.exists("Smart Invoice Settings", COMPANY):
        settings = frappe.get_doc("Smart Invoice Settings", COMPANY)
    else:
        settings = frappe.new_doc("Smart Invoice Settings")
    settings.update({
        "company": COMPANY, "environment": env, "base_url": base_url, "tpin": tpin,
        "vsdc_serial": vsdc_serial, "timeout": 5, "max_retries": 5,
    })
    settings.save(ignore_permissions=True)  # on_update initialises the device
    frappe.db.commit()

    from smart_invoice_app.app import initialize

    initialize(COMPANY)
    frappe.db.commit()
    return report()


def report():
    settings = frappe.get_doc("Smart Invoice Settings", COMPANY)
    out = {
        "initialized": settings.initialized,
        "loaded_initialization_data": settings.loaded_initialization_data,
        "status": settings.status,
        "codes": frappe.db.count("Code"),
        "item_classes": frappe.db.count("Item Class"),
        "branches": frappe.get_all("Branch", fields=["name", "custom_bhf_id"]),
        "tax_templates": frappe.get_all("Item Tax Template", filters={"company": COMPANY}, pluck="name"),
        "sync_requests": frappe.get_all("Sync Request", fields=["endpoint", "function", "status"], order_by="creation"),
    }
    print(frappe.as_json(out))
    return out
