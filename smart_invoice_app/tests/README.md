# ZRA UAT test suite

Automated checks for the ZRA Smart Invoice UAT cases (June 2024 document), run against a
mock VSDC so nothing depends on ZRA loading test data.

## Pieces

- `mock_vsdc/server.py`: a stand-in VSDC on port 8090. It validates sales payloads
  (totals per tax code, discounts, credit and debit note references), keeps registered
  item codes, and serves fixtures for the restricted flows (purchases, ASYCUDA imports).
  Control endpoints: `/__mock/requests`, `/__mock/reset`, `/__mock/mode?set=down|normal`.
- `bootstrap.py`: runs the setup wizard (company "Smart Test Co"), points Smart Invoice
  Settings at the mock and initialises the device.
- `test_uat_*.py`: one module per area. Docstrings name the UAT case (T01A to T21A,
  T01B to T11B, Part A checks).

## Running (Frappe/ERPNext v15 or v16 bench)

```bash
# 1. start the mock (from the bench, with the app on the Python path)
python -m smart_invoice_app.tests.mock_vsdc.server --port 8090 &

# 2. a fresh site with both apps
bench new-site uat.localhost --install-app erpnext --install-app smart_invoice_app --install-app smart_invoice_api
bench --site uat.localhost set-config allow_tests true
bench --site uat.localhost execute smart_invoice_app.tests.bootstrap.run --kwargs "{'base_url': 'http://localhost:8090'}"

# 3. run a module (sales, offline, purchases, stock, master_data, imports, printing, part_a)
bench --site uat.localhost run-tests --module smart_invoice_app.tests.test_uat_sales
```

Use a throwaway site: the tests create companies, items, invoices and stock.
