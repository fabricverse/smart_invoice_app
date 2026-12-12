"""Mock ZRA Smart Invoice VSDC for automated tests.

Stdlib only, so it runs anywhere:
    python -m smart_invoice_app.tests.mock_vsdc.server --port 8090

It answers every VSDC endpoint the apps call. Restricted flows (ASYCUDA imports,
LPO, purchases pulled from ZRA) are served from fixtures so tests never need ZRA
to load data. saveSales applies the arithmetic checks below and answers 910 when
an invoice is internally inconsistent, so tax bugs fail loudly.

Control endpoints (GET):
    /__mock/requests        every request received, as JSON
    /__mock/reset           clear recorded requests and counters
    /__mock/mode?set=X      X = normal | down (every call answers 503)
"""

import argparse
import json
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

FIXTURES = Path(__file__).parent / "fixtures"
TOLERANCE = 0.01  # ZMW. TODO confirm ZRA's rounding tolerance against the sandbox.

VAT_CODES = ["A", "B", "C1", "C2", "C3", "D", "E", "RVAT"]
HEADER_CODES = ["A", "B", "C1", "C2", "C3", "D", "Rvat", "E", "F", "Ipl1", "Ipl2", "Tl", "Ecm", "Exeeg", "Tot"]

STATE = {"requests": [], "mode": "normal", "rcpt_no": 0, "imports_done": {}, "lock": threading.Lock()}
ITEMS_FILE = Path("/tmp/mock_vsdc_items.json")  # registered itemCd per tpin, survives restarts


def registered_items():
    return set(json.loads(ITEMS_FILE.read_text())) if ITEMS_FILE.exists() else set()


def register_item(tpin, item_cd):
    items = registered_items()
    items.add(f"{tpin}:{item_cd}")
    ITEMS_FILE.write_text(json.dumps(sorted(items)))


def unknown_items(tpin, codes):
    known = registered_items()
    return [c for c in codes if f"{tpin}:{c}" not in known]


def now():
    return datetime.now().strftime("%Y%m%d%H%M%S")


def ok(data=None, msg="It is succeeded"):
    return {"resultCd": "000", "resultMsg": msg, "resultDt": now(), "data": data}


def fail(code, msg):
    return {"resultCd": code, "resultMsg": msg, "resultDt": now(), "data": None}


def fixture(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def require(body, *fields):
    missing = [f for f in fields if body.get(f) in (None, "")]
    if missing:
        return fail("910", f"Request parameter error: missing {', '.join(missing)}")
    return None


def close(a, b):
    return abs(float(a or 0) - float(b or 0)) <= TOLERANCE


def validate_sales(body):
    """Checks that hold for any valid invoice, whatever the tax code.

    Returns a list of problems. Each one names the field so a failing test says why.
    """
    problems = []
    items = body.get("itemList") or []
    if body.get("totItemCnt") != len(items):
        problems.append(f"totItemCnt {body.get('totItemCnt')} != {len(items)} items")
    if not items:
        problems.append("itemList is empty")

    sum_tot = sum(float(i.get("totAmt") or 0) for i in items)
    if not close(body.get("totAmt"), sum_tot):
        problems.append(f"totAmt {body.get('totAmt')} != sum of item totAmt {round(sum_tot, 4)}")

    for idx, i in enumerate(items, start=1):
        cats = [i.get("vatCatCd"), i.get("taxCatCd"), i.get("iplCatCd"), i.get("tlCatCd"), i.get("exciseTxCatCd")]
        if not any(cats):
            problems.append(f"item {idx} ({i.get('itemCd')}) has no tax category code")
        if i.get("prc") is not None and i.get("qty") is not None:
            if not close(float(i["prc"]) * float(i["qty"]), i.get("splyAmt")):
                problems.append(f"item {idx} splyAmt {i.get('splyAmt')} != prc x qty")
        if not close(float(i.get("splyAmt") or 0) - float(i.get("dcAmt") or 0), i.get("totAmt")):
            problems.append(f"item {idx} totAmt {i.get('totAmt')} != splyAmt - dcAmt")

    # Per VAT category: header taxable and tax amounts equal the sum over items.
    for code in VAT_CODES:
        key = code.title() if code == "RVAT" else code
        rows = [i for i in items if (i.get("vatCatCd") or "").upper() == code]
        taxbl = sum(float(i.get("vatTaxblAmt") or 0) for i in rows)
        tax = sum(float(i.get("vatAmt") or 0) for i in rows)
        if not close(body.get(f"taxblAmt{key}"), taxbl):
            problems.append(f"taxblAmt{key} {body.get(f'taxblAmt{key}')} != items {round(taxbl, 4)}")
        if not close(body.get(f"taxAmt{key}"), tax):
            problems.append(f"taxAmt{key} {body.get(f'taxAmt{key}')} != items {round(tax, 4)}")

    if body.get("rcptTyCd") == "R" and not body.get("orgInvcNo"):
        problems.append("credit note without orgInvcNo")
    if body.get("rcptTyCd") == "R" and not body.get("rfdRsnCd"):
        problems.append("credit note without rfdRsnCd")
    if body.get("rcptTyCd") == "D" and not body.get("orgInvcNo"):
        problems.append("debit note without orgInvcNo")
    if body.get("rcptTyCd") == "D" and not body.get("dbtRsnCd"):
        problems.append("debit note without dbtRsnCd")
    return problems


def save_sales(body):
    if err := require(body, "tpin", "bhfId", "cisInvcNo", "salesDt", "rcptTyCd"):
        return err
    problems = validate_sales(body)
    missing = unknown_items(body["tpin"], [i.get("itemCd") for i in body.get("itemList") or []])
    if missing:
        problems.append(f"item codes not registered with saveItem: {', '.join(map(str, missing))}")
    if problems:
        return fail("910", "; ".join(problems))
    with STATE["lock"]:
        STATE["rcpt_no"] += 1
        no = STATE["rcpt_no"]
    sdc = "SDC0010000001"
    return ok({
        "rcptNo": no,
        "intrlData": f"MOCKINTERNALDATA{no:06d}",
        "rcptSign": f"MOCKSIGN{no:010d}",
        "vsdcRcptPbctDate": now(),
        "sdcId": sdc,
        "mrcNo": "MOCKMRC001",
        "qrCodeUrl": f"https://sandboxportal.zra.org.zm/common/link/ebm/receipt/indexEbmReceiptData?Data={body['tpin']}{body['bhfId']}{no}",
    })


def save_item(body):
    if err := require(body, "tpin", "bhfId", "itemCd", "itemClsCd", "itemNm", "itemTyCd", "orgnNatCd", "pkgUnitCd", "qtyUnitCd"):
        return err
    vat = body.get("vatCatCd")
    if vat and vat.upper() not in VAT_CODES + ["TOT"]:
        return fail("910", f"vatCatCd {vat!r} is not a valid tax category code")
    for field in ("iplCatCd", "tlCatCd", "exciseTxCatCd"):
        if body.get(field) is not None and not str(body[field]).isalnum():
            return fail("910", f"{field} {body[field]!r} is not a valid code")
    register_item(body["tpin"], body["itemCd"])
    return ok()


def known_items_or_fail(body, list_field):
    missing = unknown_items(body["tpin"], [i.get("itemCd") for i in body.get(list_field) or []])
    if missing:
        return fail("910", f"item codes not registered with saveItem: {', '.join(map(str, missing))}")
    return ok()


def select_import_items(body):
    if err := require(body, "tpin", "bhfId"):
        return err
    data = fixture("import_items")
    # Items already approved or rejected are no longer pending, so ZRA stops returning them.
    data["itemList"] = [
        i for i in data["itemList"] if (str(i["taskCd"]), int(i["itemSeq"])) not in STATE["imports_done"]
    ]
    return ok(data)


def update_import_items(body):
    if err := require(body, "tpin", "bhfId", "taskCd", "dclDe"):
        return err
    rows = body.get("importItemList") or []
    if not rows:
        return fail("910", "importItemList is empty")
    known = {(str(i["taskCd"]), int(i["itemSeq"])) for i in fixture("import_items")["itemList"]}
    for row in rows:
        if err := require(row, "itemSeq", "hsCd", "itemClsCd", "itemNm", "imptItemSttsCd"):
            return err
        if str(row["imptItemSttsCd"]) not in ("3", "4"):
            return fail("910", f"imptItemSttsCd must be 3 (approved) or 4 (rejected), got {row['imptItemSttsCd']}")
        key = (str(body["taskCd"]), int(row["itemSeq"]))
        if key not in known:
            return fail("910", f"unknown import item {key}")
    for row in rows:
        STATE["imports_done"][(str(body["taskCd"]), int(row["itemSeq"]))] = str(row["imptItemSttsCd"])
    return ok()


def simple_ok(*fields):
    def handler(body):
        if err := require(body, *fields):
            return err
        return ok()
    return handler


ROUTES = {
    "/initializer/selectInitInfo": lambda b: require(b, "tpin", "bhfId", "dvcSrlNo") or ok(fixture("init_info")),
    "/code/selectCodes": lambda b: require(b, "tpin", "bhfId") or ok(fixture("codes")),
    "/itemClass/selectItemsClass": lambda b: require(b, "tpin", "bhfId") or ok(fixture("item_classes")),
    "/branches/selectBranches": lambda b: require(b, "tpin", "bhfId") or ok(fixture("branches")),
    "/branches/saveBrancheCustomers": simple_ok("tpin", "bhfId", "custTpin", "custNm"),
    "/branches/saveBrancheUser": simple_ok("tpin", "bhfId", "userId", "userNm"),
    "/items/saveItem": save_item,
    "/items/updateItem": save_item,
    "/items/selectItems": lambda b: require(b, "tpin", "bhfId") or ok({"itemList": []}),
    "/items/saveItemComposition": simple_ok("tpin", "bhfId", "itemCd"),
    "/trnsSales/saveSales": save_sales,
    "/trnsPurchase/savePurchase": simple_ok("tpin", "bhfId", "spplrTpin", "spplrInvcNo"),
    "/trnsPurchase/selectTrnsPurchaseSales": lambda b: require(b, "tpin", "bhfId") or ok(fixture("purchases")),
    "/imports/selectImportItems": select_import_items,
    "/imports/updateImportItems": update_import_items,
    "/stock/saveStockItems": lambda b: require(b, "tpin", "bhfId", "sarTyCd") or known_items_or_fail(b, "itemList"),
    "/stockMaster/saveStockMaster": lambda b: require(b, "tpin", "bhfId") or known_items_or_fail(b, "stockItemList"),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, status, payload):
        raw = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/__mock/requests":
            return self.send_json(200, STATE["requests"])
        if url.path == "/__mock/reset":
            STATE["requests"].clear()
            STATE["rcpt_no"] = 0
            STATE["imports_done"].clear()
            return self.send_json(200, {"ok": True})
        if url.path == "/__mock/mode":
            STATE["mode"] = parse_qs(url.query).get("set", ["normal"])[0]
            return self.send_json(200, {"mode": STATE["mode"]})
        if STATE["mode"] == "down":
            return self.send_json(503, {"error": "mock VSDC is down"})
        # verify_connection() does a GET on the base URL and wants a 200.
        return self.send_json(200, {"status": "mock VSDC up"})

    def do_POST(self):
        if STATE["mode"] == "down":
            return self.send_json(503, {"error": "mock VSDC is down"})
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self.send_json(200, fail("911", "Request body is not valid JSON"))
        route = ROUTES.get(path)
        response = route(body) if route else fail("912", f"Unknown endpoint {path}")
        STATE["requests"].append({"endpoint": path, "request": body, "response": response})
        self.send_json(200, response)


def serve(port=8090, host="0.0.0.0"):
    server = ThreadingHTTPServer((host, port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8090)
    serve(parser.parse_args().port)
