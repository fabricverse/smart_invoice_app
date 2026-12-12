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

## Browser tests (Playwright)

`browser/uat_browser.test.js` drives ERPNext desk the way a UAT tester does: branch picker,
a sale submitted from the form and its print preview (T13A, T11B), a credit note from the
invoice's Create menu (T09B), an offline sale that prints as pending and is sent once the
VSDC is back (T20A, T21A), and the mandatory ZRA fields on Item (T01B).

Needs the site above served over HTTP (`bench serve` or `bench start`) with a background
worker running, `allow_tests` set, and Node with the `playwright` package:

```bash
BASE_URL=http://localhost:8000 UAT_USER=Administrator UAT_PASSWORD=admin \
  SHOTS=./uat-screenshots node --test smart_invoice_app/tests/browser/uat_browser.test.js
```

Each step saves a screenshot to `$SHOTS`. The helper endpoints in `browser_fixtures.py`
refuse to run unless the site has `allow_tests`.
