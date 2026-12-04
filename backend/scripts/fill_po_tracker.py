"""Fill the "PO Tracker (Easy Trade)" tab of the Order Status workbook from an Easy Trade export.

    cd backend
    .venv\\Scripts\\python scripts\\fill_po_tracker.py

What it does, every time it is run:
  1. reads scripts/po_tracker_easytrade.csv (or the file given with --csv),
  2. clears the tab's data rows and writes every line from the file,
  3. puts the sheet's own formulas back in the calculated columns (S.No, delay, category, amounts, months, flag).

The service account in backend/secrets/*.json must be an **Editor** on the workbook. Reader is not enough: the
sheet's owner has to open Share and change its access, otherwise this stops with a 403 and changes nothing.
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys
import time

from google.auth.transport.requests import AuthorizedSession
from google.oauth2.service_account import Credentials

SHEET_ID = "1_qotGLwvg50KScUYij7sLYv7O2DANifLL-AhdGt0VzE"
TAB = "PO Tracker (Easy Trade)"
API = "https://sheets.googleapis.com/v4/spreadsheets"
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
BATCH = 500                     # rows per write; Google is happy well above this, this keeps each call small
HERE = os.path.dirname(os.path.abspath(__file__))

# column letter -> the formula for row 2; Google shifts the row numbers down the column for us.
FORMULAS = {
    "A": "=ROW()-1",
    "F": '=IF(E2<>"",MAX(E2-D2,0),IF(T2>0,MAX(TODAY()-D2,0),0))',
    "J": ('=IF(REGEXMATCH(UPPER(I2),"^SKD"),"SKD",IF(REGEXMATCH(UPPER(I2),"CORD"),"CO-ORD SET",'
          'IF(REGEXMATCH(UPPER(I2),"KAFT"),"KAFTAN-PANT",IF(REGEXMATCH(UPPER(I2),"KURTI.?PANT|KURTI.?PL|KURTA.?PAL|KURTA.?PANT"),"KURTA PANT",'
          'IF(REGEXMATCH(UPPER(I2),"MIDI"),"MIDDI",IF(REGEXMATCH(UPPER(I2),"WESTERN"),"INDO WESTERN",'
          'IF(REGEXMATCH(UPPER(I2),"^TOP"),"TOP",IF(REGEXMATCH(UPPER(I2),"GOWN"),"GOWN",'
          'IF(REGEXMATCH(UPPER(I2),"KURTI"),"KURTI",TRIM(REGEXREPLACE(UPPER(I2),"[ -]*[0-9]+.*$","")))))))))))'),
    "P": '=IF(O2="","",N2-O2)',
    "Q": "=M2*N2",
    "S": '=R2*IF(O2="",N2,O2)',
    "T": "=M2-R2",
    "U": "=T2*N2",
    "Z": '=TEXT(B2,"MMMyyyy")',
    "AA": '=TEXT(D2,"MMMyyyy")',
    "AF": '=IF(N2=0,"RATE 0",IF(AND(O2<>"",O2<>N2),"RATE DIFF",""))',
}
CALC = set(FORMULAS)


def col_index(letter: str) -> int:
    n = 0
    for ch in letter:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def service_account(path: str | None) -> dict:
    path = path or os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "")
    if not path:
        found = sorted(glob.glob(os.path.join(HERE, "..", "secrets", "*.json")))
        if not found:
            sys.exit("No service account JSON found. Put it in backend/secrets/ or pass --key.")
        path = found[0]
    with open(path, encoding="utf-8") as fh:
        info = json.load(fh)
    if "private_key" in info:
        info["private_key"] = str(info["private_key"]).replace("\\n", "\n")
    return info


def read_rows(csv_path: str) -> tuple[list[str], list[list]]:
    with open(csv_path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.reader(fh))
    if not rows:
        sys.exit(f"{csv_path} is empty.")
    head, body = rows[0], [r for r in rows[1:] if any(c.strip() for c in r)]
    width = len(head)
    out = []
    for r in body:
        r = (r + [""] * width)[:width]
        # numbers go in as numbers so the sheet can add them up; everything else stays text
        out.append([_cell(v, i) for i, v in enumerate(r)])
    return head, out


_NUMERIC = {12, 13, 14, 17, 32}      # Order Qty, Po Rate, Actual Rate, Received Qty, Easy Trade Line ID


def _cell(v: str, i: int):
    v = v.strip()
    if not v:
        return ""
    if i in _NUMERIC:
        try:
            f = float(v)
            return int(f) if f.is_integer() else f
        except ValueError:
            return v
    return v


def call(session, method: str, url: str, **kw):
    for attempt in range(4):
        resp = getattr(session, method)(url, timeout=120, **kw)
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code in (429, 500, 502, 503, 504) and attempt < 3:
            time.sleep(2 ** attempt)
            continue
        try:
            msg = resp.json().get("error", {}).get("message", resp.text[:300])
        except Exception:
            msg = resp.text[:300]
        if resp.status_code == 403:
            msg += ("\n\nThe service account can read this workbook but not write to it. Open the Order Status "
                    "(2026-2027) sheet, click Share, find the flo-wing-dashboard service account and change it "
                    "from Viewer to Editor, then run this again.")
        sys.exit(f"Google API {resp.status_code}: {msg}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Fill the PO Tracker (Easy Trade) tab from a CSV export.")
    ap.add_argument("--csv", default=os.path.join(HERE, "po_tracker_easytrade.csv"))
    ap.add_argument("--key", default=None, help="service account JSON (default: backend/secrets/*.json)")
    ap.add_argument("--sheet", default=SHEET_ID)
    ap.add_argument("--tab", default=TAB)
    args = ap.parse_args()

    head, rows = read_rows(args.csv)
    print(f"{len(rows):,} lines read from {os.path.basename(args.csv)} ({len(head)} columns)")
    session = AuthorizedSession(Credentials.from_service_account_info(service_account(args.key), scopes=SCOPES))
    base = f"{API}/{args.sheet}"

    meta = call(session, "get", base, params={"fields": "sheets.properties"})
    want = args.tab.strip().lower()
    prop = next((s["properties"] for s in meta["sheets"] if s["properties"]["title"].strip().lower() == want), None)
    if prop is None:
        sys.exit(f"The workbook has no tab called {args.tab!r}.")
    tab_id, title = prop["sheetId"], prop["properties"]["title"] if "properties" in prop else prop["title"]
    need_rows = len(rows) + 1
    grid = prop.get("gridProperties", {})
    quoted = "'" + title.replace("'", "''") + "'"

    requests = []
    if grid.get("rowCount", 0) < need_rows:
        requests.append({"appendDimension": {"sheetId": tab_id, "dimension": "ROWS",
                                             "length": need_rows - grid["rowCount"] + 50}})
    if grid.get("columnCount", 0) < len(head):
        requests.append({"appendDimension": {"sheetId": tab_id, "dimension": "COLUMNS",
                                             "length": len(head) - grid["columnCount"]}})
    # wipe every old data row, so a shorter export never leaves stale lines behind
    requests.append({"repeatCell": {"range": {"sheetId": tab_id, "startRowIndex": 1,
                                              "startColumnIndex": 0, "endColumnIndex": len(head)},
                                    "cell": {}, "fields": "userEnteredValue"}})
    call(session, "post", f"{base}:batchUpdate", json={"requests": requests})
    print("old rows cleared")

    call(session, "put", f"{base}/values/{quoted}!A1",
         params={"valueInputOption": "RAW"}, json={"values": [head]})
    for start in range(0, len(rows), BATCH):
        part = rows[start:start + BATCH]
        call(session, "put", f"{base}/values/{quoted}!A{start + 2}",
             params={"valueInputOption": "USER_ENTERED"}, json={"values": part})
        print(f"  rows {start + 2:,}-{start + 1 + len(part):,} written")

    last = len(rows) + 1
    fx = [{"repeatCell": {"range": {"sheetId": tab_id, "startRowIndex": 1, "endRowIndex": last,
                                    "startColumnIndex": col_index(c), "endColumnIndex": col_index(c) + 1},
                          "cell": {"userEnteredValue": {"formulaValue": f}}, "fields": "userEnteredValue"}}
          for c, f in FORMULAS.items()]
    # date columns otherwise keep whatever format was left in them, so one tab can end up showing two date styles
    fx += [{"repeatCell": {"range": {"sheetId": tab_id, "startRowIndex": 1, "endRowIndex": last,
                                     "startColumnIndex": c, "endColumnIndex": c + n},
                           "cell": {"userEnteredFormat": {"numberFormat": {"type": "DATE", "pattern": "dd/mm/yyyy"}}},
                           "fields": "userEnteredFormat.numberFormat"}}
           for c, n in ((1, 1), (3, 2), (29, 1))]
    call(session, "post", f"{base}:batchUpdate", json={"requests": fx})
    print(f"formulas restored in {len(FORMULAS)} columns, dates set to dd/mm/yyyy")
    print(f"done - rows 2 to {last:,} of '{title}' are now the Easy Trade order book")


if __name__ == "__main__":
    main()
