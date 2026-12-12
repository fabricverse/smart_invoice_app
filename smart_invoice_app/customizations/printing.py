"""Original versus copy marking on printed Smart Invoices (UAT T11B, Part A check 7).

Frappe writes an Access Log entry (method "Print") whenever a document is rendered
through the print view: the Print button, PDF downloads and email attachments all go
through it. The desk print preview does not. The page is rendered before its log entry
is written, so the first print shows ORIGINAL and every later one shows COPY.
The old check needed two entries, so the second print still said ORIGINAL, and it
matched any doctype with the same document name.
"""

import frappe


def is_reprint(doc):
    if not doc or not doc.get("name") or doc.get("docstatus") != 1:
        return False
    return bool(
        frappe.db.exists(
            "Access Log",
            {"export_from": doc.doctype, "reference_document": doc.name, "method": "Print"},
        )
    )
