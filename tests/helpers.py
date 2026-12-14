from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font
HDR = ["Item No", "Description", "Unit", "Quantity", "Rate", "Amount"]
def book(path, rows, sheet="Bill 1", hidden_sheet=None):
    """rows: list of (desc, unit, qty, rate, amount|'f', font)"""
    wb = Workbook(); ws = wb.active; ws.title = sheet; ws.append(HDR)
    for i, r in enumerate(rows, 2):
        desc, unit, q, rt, a, *f = r + (None,) * (6 - len(r)) if len(r) < 6 else r
        ws.append(["", desc, unit, q, rt, (q * rt if a == "calc" and q is not None and rt is not None else (None if a == "calc" else a))])
        if f and f[0]: ws.cell(row=i, column=2).font = f[0]
    if hidden_sheet:
        h = wb.create_sheet(hidden_sheet); h.append(HDR); h.append(["", "Extra works for contractor", "item", 1, 1000, 1000]); h.sheet_state = "hidden"
    wb.save(path); return path
U = Font(underline="single"); B = Font(bold=True); I = Font(italic=True)
def titles(res, cat=None): return [f["title"] for f in res["findings"] if cat is None or f["category"] == cat]
