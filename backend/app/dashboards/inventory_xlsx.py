"""A list of designs as an Excel file: a tiny photo, every figure of the table, filters on each column."""
from __future__ import annotations

import io

import pandas as pd

from . import inventory as inv

PHOTO_ROWS = 400        # photos for the first designs of the list only (keeps the file a sensible size); Easy Trade photos come 10 at a time
THUMB = (70, 88)        # photo size in the sheet (pixels)
HEADS = ["Photo", "Design", "Vendor no.", "Colour", "Vendor", "Outfit", "Rate", "Came in (pcs)", "Sold (pcs)", "% sold", "Sold, last 30 days",
         "Pieces left", "% of stock", "Value", "No sale for (days)", "Lot age (days)", "Last lot", "How it is doing"]
WIDTHS = [11, 22, 18, 12, 24, 14, 9, 11, 10, 8, 11, 10, 9, 12, 12, 11, 12, 30]


def photo_ids(d: pd.DataFrame, kind: str, rank: str) -> list[int]:
    s, _shown, _total = inv.list_frame(d, kind, rank)
    return [int(i) for i in s["id"].head(PHOTO_ROWS)]


def _thumb(raw: bytes | None):
    """The photo as a small JPEG, or None when it cannot be read."""
    if not raw:
        return None
    try:
        from PIL import Image

        im = Image.open(io.BytesIO(raw)).convert("RGB")
        im.thumbnail((int(THUMB[0] * 1.5), int(THUMB[1] * 1.5)))   # a little larger than shown, so it stays sharp when zoomed
        out = io.BytesIO()
        im.save(out, "JPEG", quality=72)
        return out.getvalue(), im.size
    except Exception:
        return None


def build_xlsx(d: pd.DataFrame, kind: str, rank: str, title: str, photo) -> bytes:
    """`photo(id)` gives the photo bytes held already (or None)."""
    import xlsxwriter

    s, _shown, total = inv.list_frame(d, kind, rank)
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    ws = wb.add_worksheet("Stuck stock" if kind == "stuck" else "Biggest stock")
    head = wb.add_format({"bold": True, "bg_color": "#1f2a44", "font_color": "#ffffff", "valign": "vcenter", "text_wrap": True, "border": 1})
    txt = wb.add_format({"valign": "vcenter"})
    num = wb.add_format({"valign": "vcenter", "num_format": "#,##0"})
    pct = wb.add_format({"valign": "vcenter", "num_format": "0.0"})
    money = wb.add_format({"valign": "vcenter", "num_format": "#,##0"})
    ws.write(0, 0, f"{title} - {'stuck stock' if kind == 'stuck' else 'biggest stock'}, {'least sold first' if rank == 'sold' else 'most pieces first'}", wb.add_format({"bold": True, "font_size": 13}))
    ws.write(1, 0, f"{len(s):,} designs, {int(s['left'].sum()):,} pieces, Rs {float(s['value'].sum()):,.0f} at purchase rate. Value is at purchase rate. "
                   f"Photos for the first {PHOTO_ROWS} designs.", wb.add_format({"italic": True, "font_color": "#6b7488"}))
    top = 3
    with_photo = 0
    for c, (h, w) in enumerate(zip(HEADS, WIDTHS)):
        ws.write(top, c, h, head)
        ws.set_column(c, c, w)
    ws.set_row(top, 32)
    for n, (_, r) in enumerate(s.iterrows()):
        row = top + 1 + n
        ws.set_row(row, 66)
        t = _thumb(photo(int(r["id"]))) if n < PHOTO_ROWS else None
        if t:
            data, (w, h) = t
            with_photo += 1
            k = min(THUMB[0] / w, THUMB[1] / h)   # shown at half the stored size
            ws.insert_image(row, 0, "photo.jpg", {"image_data": io.BytesIO(data), "x_scale": k, "y_scale": k,
                                                 "x_offset": 2, "y_offset": 2, "object_position": 1})
        ws.write(row, 1, r["code"], txt)
        ws.write(row, 2, inv._short_vno(r["desc"], r["code"]), txt)
        ws.write(row, 3, r["colour"], txt)
        ws.write(row, 4, r["vendor"], txt)
        ws.write(row, 5, r["outfit"], txt)
        ws.write_number(row, 6, float(r["rate"]), money)
        ws.write_number(row, 7, int(r["kept"]), num)
        ws.write_number(row, 8, int(r["sold"]), num)
        ws.write_number(row, 9, float(r["sold_pct"]), pct)
        ws.write_number(row, 10, int(r["s30"]), num)
        ws.write_number(row, 11, int(r["left"]), num)
        ws.write_number(row, 12, round(float(r["left"]) / total * 100, 1), pct)
        ws.write_number(row, 13, float(r["value"]), money)
        ws.write_number(row, 14, int(r["idle"]), num)
        ws.write_number(row, 15, int(r["age"]), num)
        ws.write(row, 16, inv._day(r["last_in"]) or "", txt)
        ws.write(row, 17, ", ".join(inv.TAG_WORDS[t] for t in inv.design_tags(r)) or "Slow", txt)
    wanted = min(len(s), PHOTO_ROWS)
    if wanted > with_photo:
        ws.write(2, 0, f"{with_photo:,} of the first {wanted:,} designs have a photo. The rest have none in Easy Trade, or have not loaded yet: download again in a minute to get more.",
                 wb.add_format({"italic": True, "font_color": "#b3261e"}))
    if len(s):
        ws.autofilter(top, 0, top + len(s), len(HEADS) - 1)
    ws.freeze_panes(top + 1, 2)
    wb.close()
    return buf.getvalue()
