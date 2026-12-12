import frappe


def execute():
    """An earlier fixture set every site's Sales Invoice default warehouse to one
    client's warehouse ("Pastry - OFL"). Remove it where it is still that value."""
    name = "Sales Invoice-set_warehouse-default"
    if frappe.db.get_value("Property Setter", name, "value") == "Pastry - OFL":
        frappe.delete_doc("Property Setter", name, ignore_permissions=True)
        frappe.clear_cache(doctype="Sales Invoice")
