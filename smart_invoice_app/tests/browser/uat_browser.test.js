// Browser tests for the ZRA UAT flows a tester clicks through in ERPNext desk.
// Needs: a site prepared as in ../README.md (bootstrap + mock VSDC), served over HTTP,
// with allow_tests set. Run: BASE_URL=http://localhost:8000 node --test tests/browser/
// Screenshots of each step go to $SHOTS (default ./uat-screenshots).
const { test, before, after } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const BASE = process.env.BASE_URL || "http://localhost:8000";
const USER = process.env.UAT_USER || "Administrator";
const PASSWORD = process.env.UAT_PASSWORD || "admin";
const SHOTS = process.env.SHOTS || path.resolve("uat-screenshots");
const FIX = "smart_invoice_app.tests.browser_fixtures";

let browser, page, fixtures;

async function shot(name) {
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: false });
}

async function call(method, args = {}) {
  return page.evaluate(
    async ([m, a]) => (await frappe.call({ method: m, args: a })).message,
    [method, args]
  );
}

async function waitFor(fn, arg, label, timeout = 30000) {
  try {
    await page.waitForFunction(fn, arg, { timeout });
  } catch (e) {
    await shot(`FAILED-${label}`).catch(() => {});
    const modal = await page.evaluate(() => $(".modal.show").text().replace(/\s+/g, " ").trim().slice(0, 600)).catch(() => "");
    const msgs = await page.evaluate(() => $(".msgprint, .alert-message").text().replace(/\s+/g, " ").trim().slice(0, 300)).catch(() => "");
    throw new Error(`${label}: timed out. Dialog: ${modal || "none"} ${msgs}`);
  }
}

async function waitIdle() {
  await page.waitForFunction(() => !window.frappe?.request?.ajax_count && !$(".freeze").length, null, { timeout: 30000 }).catch(() => {});
  await page.waitForTimeout(500);
}

async function dismissDialogs() {
  // Close any message dialog (alerts from syncing) so the next click lands
  for (let i = 0; i < 3; i++) {
    const open = await page.$(".modal.show .btn-modal-close, .modal.show .modal-header .close");
    if (!open) break;
    await open.click().catch(() => {});
    await page.waitForTimeout(400);
  }
}

async function newSalesInvoice(rows, extra = {}) {
  await page.goto(`${BASE}/app/sales-invoice/new`);
  await page.waitForFunction(() => window.cur_frm && cur_frm.doctype === "Sales Invoice" && cur_frm.is_new());
  // The branch picker restores the session branch after each page load
  await waitFor(() => frappe.session.branch_doc_name, null, "session-branch", 15000);
  await waitIdle();
  await page.evaluate(async ([fx, extra]) => {
    await cur_frm.set_value("customer", fx.customer);
    for (const [k, v] of Object.entries(extra)) await cur_frm.set_value(k, v);
    cur_frm.clear_table("items");
    cur_frm.refresh_field("items");
  }, [fixtures, extra]);
  await waitIdle();
  for (const [i, r] of rows.entries()) {
    await page.evaluate(async (item) => {
      const row = cur_frm.add_child("items");
      await frappe.model.set_value(row.doctype, row.name, "item_code", item);
    }, r.item);
    // item_code fetches name, UOM, accounts and tax template from the server
    await page.waitForFunction((i) => cur_frm.doc.items[i] && cur_frm.doc.items[i].item_name && cur_frm.doc.items[i].uom, i, { timeout: 15000 });
    await waitIdle();
    await page.evaluate(async ([i, r]) => {
      const row = cur_frm.doc.items[i];
      await frappe.model.set_value(row.doctype, row.name, "qty", r.qty);
      await frappe.model.set_value(row.doctype, row.name, "rate", r.rate);
    }, [i, r]);
    await waitIdle();
  }
  await page.evaluate(() => cur_frm.refresh_field("items"));
}

async function saveAndSubmit(label) {
  await page.keyboard.press("Control+s");
  await waitFor(() => !cur_frm.is_new() && !cur_frm.is_dirty(), null, `${label}-save`);
  await waitIdle();
  await dismissDialogs();
  await shot(`${label}-saved`);
  await page.click(".page-actions .primary-action");
  await page.waitForSelector(".modal.show .btn-primary", { timeout: 10000 });
  await page.click(".modal.show .btn-primary"); // "Permanently Submit?" Yes
  await waitFor(() => cur_frm.doc.docstatus === 1, null, `${label}-submit`, 60000);
  await waitIdle();
  await shot(`${label}-submitted`);
  return page.evaluate(() => cur_frm.doc.name);
}

async function reloadDoc() {
  await page.evaluate(() => cur_frm.reload_doc());
  await waitIdle();
  return page.evaluate(() => cur_frm.doc);
}

async function printPreviewText(doctype, name) {
  await page.goto(`${BASE}/app/print/${encodeURIComponent(doctype)}/${encodeURIComponent(name)}`);
  await page.waitForSelector(".print-preview, .print-format-container iframe, iframe.print-format-container", { timeout: 30000 }).catch(() => {});
  await page.waitForTimeout(2500);
  let text = "";
  for (const f of page.frames()) {
    text += await f.evaluate(() => document.body ? document.body.innerText : "").catch(() => "");
  }
  return text;
}

before(async () => {
  fs.mkdirSync(SHOTS, { recursive: true });
  browser = await chromium.launch();
  page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  await page.goto(`${BASE}/login`);
  await page.fill("#login_email", USER);
  await page.fill("#login_password", PASSWORD);
  await page.click(".btn-login");
  await page.waitForURL(/\/app/);
  await page.waitForFunction(() => window.frappe && frappe.boot);
  await page.waitForTimeout(2000);
});

after(async () => {
  if (fixtures) await call(`${FIX}.mock`, { mode: "normal" }).catch(() => {});
  await browser?.close();
});

test("branch picker sets the working branch", async () => {
  const dialog = await page.waitForSelector(".modal.show", { timeout: 8000 }).catch(() => null);
  if (dialog) {
    await shot("01-branch-picker");
    await page.selectOption(".modal.show select", { label: "STC - Headquarter" }).catch(() => {});
    await page.click(".modal.show .btn-primary");
    await waitIdle();
  } else {
    // Already set this session: open the switcher and pick HQ anyway
    await page.click("#navbar-branch-switcher button");
    await page.waitForSelector(".modal.show select");
    await page.selectOption(".modal.show select", { label: "STC - Headquarter" });
    await page.click(".modal.show .btn-primary");
    await waitIdle();
  }
  await page.waitForFunction(() => frappe.session.branch_doc_name, null, { timeout: 10000 });
  const label = await page.textContent("#navbar-branch-switcher .branch-label");
  assert.match(label, /Headquarter/);
  await shot("02-branch-set");
  fixtures = await call(`${FIX}.setup`);
  await call(`${FIX}.mock`, { mode: "reset" });
});

test("T13A / T11B: sale submitted in the desk is fiscalised and prints as a tax invoice", async () => {
  await newSalesInvoice([{ item: fixtures.item, qty: 2, rate: 116 }]);
  const name = await saveAndSubmit("03-sale");
  const doc = await reloadDoc();
  assert.ok(doc.custom_receipt_no, "no ZRA receipt number on the submitted invoice");
  assert.ok(doc.custom_sdc_id, "no SDC ID");
  assert.equal(doc.grand_total, 232);
  const sent = (await call(`${FIX}.mock_requests`, { endpoint: "/trnsSales/saveSales" })).filter((r) => r.request.cisInvcNo === name);
  assert.equal(sent.length, 1, "saveSales not sent exactly once");
  assert.equal(sent[0].response.resultCd, "000", JSON.stringify(sent[0].response));
  assert.equal(sent[0].request.totAmt, 232);
  assert.equal(sent[0].request.taxAmtA, 32);
  const text = await printPreviewText("Sales Invoice", name);
  await shot("04-sale-print-preview");
  assert.match(text, /TAX INVOICE/);
  assert.match(text, new RegExp(doc.custom_sdc_id));
  assert.match(text, /Standard Rated\(16%\)/);
  fixtures.lastInvoice = name;
});

test("T09B: credit note from the invoice's Create menu", async () => {
  await page.goto(`${BASE}/app/sales-invoice/${fixtures.lastInvoice}`);
  await page.waitForFunction((n) => window.cur_frm && cur_frm.doc.name === n, fixtures.lastInvoice);
  await waitIdle();
  await page.click('.inner-group-button[data-label="Create"] button, .btn-group:has(> button:has-text("Create")) > button');
  await page.click('.dropdown-menu.show .dropdown-item:has-text("Return / Credit Note")');
  await page.waitForFunction(() => cur_frm.doc.is_return === 1 && cur_frm.is_new(), null, { timeout: 15000 });
  await waitIdle();
  await page.evaluate(async () => {
    const reason = (await frappe.db.get_list("Code", { filters: { cd_cls: "32", cd: "05" }, limit: 1 }))[0].name;
    await cur_frm.set_value("custom_refund_reason", reason);
    const row = cur_frm.doc.items[0];
    await frappe.model.set_value(row.doctype, row.name, "qty", -1);
  });
  await waitIdle();
  const name = await saveAndSubmit("05-credit-note");
  const doc = await reloadDoc();
  assert.ok(doc.custom_receipt_no, "credit note not fiscalised");
  const sent = (await call(`${FIX}.mock_requests`, { endpoint: "/trnsSales/saveSales" })).filter((r) => r.request.cisInvcNo === name);
  assert.equal(sent[0].request.rcptTyCd, "R");
  assert.equal(sent[0].request.rfdRsnCd, "05");
  const text = await printPreviewText("Sales Invoice", name);
  await shot("06-credit-note-print");
  assert.match(text, /TAX CREDIT NOTE/);
});

test("T20A / T21A: offline sale is queued, prints as pending, and is sent once back online", async () => {
  await call(`${FIX}.mock`, { mode: "down" });
  await newSalesInvoice([{ item: fixtures.item, qty: 1, rate: 116 }]);
  await page.keyboard.press("Control+s");
  await page.waitForFunction(() => !cur_frm.is_new() && !cur_frm.is_dirty(), null, { timeout: 30000 });
  await waitIdle();
  await dismissDialogs();
  await page.click(".page-actions .primary-action");
  await page.waitForSelector(".modal.show .btn-primary");
  await page.click(".modal.show .btn-primary");
  await page.waitForFunction(() => cur_frm.doc.docstatus === 1, null, { timeout: 60000 });
  await page.waitForSelector('.modal.show:has-text("Smart Invoice is offline")', { timeout: 15000 });
  await shot("07-offline-notice");
  await dismissDialogs();
  const name = await page.evaluate(() => cur_frm.doc.name);
  let doc = await reloadDoc();
  assert.ok(!doc.custom_receipt_no, "offline invoice should not have a receipt number yet");
  const text = await printPreviewText("Sales Invoice", name);
  await shot("08-offline-print-pending");
  assert.match(text, /SMART INVOICE PENDING/);

  await call(`${FIX}.mock`, { mode: "normal" });
  await call(`${FIX}.resend_queued`);
  await page.goto(`${BASE}/app/sales-invoice/${name}`);
  await page.waitForFunction((n) => window.cur_frm && cur_frm.doc.name === n, name);
  doc = await reloadDoc();
  assert.ok(doc.custom_receipt_no, "queued invoice was not sent once the VSDC was back");
  await shot("09-offline-sent");
});

test("T01B: an item can't be saved without its ZRA fields", async () => {
  await page.goto(`${BASE}/app/item/new`);
  await page.waitForFunction(() => window.cur_frm && cur_frm.doctype === "Item" && cur_frm.is_new());
  await waitIdle();
  await page.evaluate(async () => {
    await cur_frm.set_value("item_code", "UAT-BROWSER-INCOMPLETE-" + Date.now());
    await cur_frm.set_value("item_group", "Products");
    await cur_frm.set_value("stock_uom", "Pieces/item [Number]");
  });
  await page.keyboard.press("Control+s");
  const dialog = await page.waitForSelector(".modal.show", { timeout: 10000 });
  const text = await dialog.innerText();
  await shot("10-item-missing-fields");
  assert.match(text, /Missing Fields|Mandatory/i);
  assert.match(text, /Item Class/i);
  assert.match(text, /Packaging Unit/i);
  assert.match(text, /Industry Tax Type/i);
  await dismissDialogs();
});
