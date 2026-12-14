"""SCOPE importer (v6).

Reads Excel / Excel-XML / text PDF BOQs *read-only* and produces:
  items  - measured line items (unchanged contract used by the tender engine)
  rows   - every meaningful row, classified (item/heading/total/text/...)
  sheets - per-sheet metadata (hidden state, hidden rows/cols, column map, audit inclusion)
Formatting (bold/italic/underline), hidden rows/columns/sheets, formulas, merged cells,
parent headings and Ditto inheritance are captured so the audit can trace every finding.
"""
from __future__ import annotations
from pathlib import Path
from typing import Any
import math, re
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter, column_index_from_string

ALIASES = {
    "item_no": ["item no", "item number", "item", "ref", "reference", "bill item", "s/n", "no."],
    "description": ["description", "work description", "particulars", "details", "work item"],
    "unit": ["unit", "uom", "unit of measurement", "method"],
    "quantity": ["quantity", "qty", "q'ty", "measured quantity"],
    "rate": ["rate", "unit rate", "price", "unit price"],
    "amount": ["amount", "total", "line total", "value", "extension", "extended amount"],
}
# Summary/cover sheets are not skipped any more: they are imported as "summary" sheets so that
# links between summary cells and section totals can be verified.
SUMMARY_WORDS = ("summary", "collection", "grand")
CONTEXT_WORDS = ("cover", "preamble", "dimension", "contents", "index")
TOTAL_RE = re.compile(r"\b(sub[\s-]?total|total|carried (?:forward|to)|c/f|b/f|brought forward|collection|grand total|sum of)\b", re.I)
DITTO_RE = re.compile(r"^\s*(ditto|do\.?|d[o0]\b\.?|idem|〃|\"|”|\u201d)\s*(.*)$", re.I)
ALLOWANCE_RE = re.compile(r"\b(provisional sum|prime cost|p\.?c\.? sum|pc sum|lump[\s-]?sum|day[\s-]?works?|contingenc\w*|allowance|provisional)\b", re.I)
ERROR_VALUES = ("#REF!", "#DIV/0!", "#NAME?", "#VALUE!", "#N/A", "#NUM!", "#NULL!")
INCLUDED_TEXT = {"incl", "included", "inc", "nil", "n/a", "na", "by others", "rate only", "r/o"}
LUMP_UNITS = {"item", "sum", "ls", "lumpsum", "lump", "pc", "ps", "no item"}


def to_num(value: Any):
    if value is None or isinstance(value, bool): return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    s = str(value).strip()
    if not s or s.startswith("="): return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("() ").replace(",", "").replace(" ", "")
    s = re.sub(r"[^0-9.+-]", "", s)
    if s in {"", ".", "-", "+"}: return None
    try:
        n = float(s); return -abs(n) if neg else n
    except ValueError:
        return None


def norm(s: str):
    s = (s or "").lower().replace("×", "x")
    s = re.sub(r"\[[^]]*\]|\([^)]*\)", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def norm_full(s: str):
    """Normalisation that keeps bracketed content (used for effective descriptions)."""
    s = (s or "").lower().replace("×", "x")
    return re.sub(r"[^a-z0-9./]+", " ", s).strip()


def _map_header(row):
    mapping = {}
    for i, cell in enumerate(row):
        t = norm(str(cell or ""))
        if not t: continue
        for key, aliases in ALIASES.items():
            if key in mapping: continue
            if any(norm(a) == t or (len(norm(a)) > 4 and norm(a) in t) for a in aliases):
                mapping[key] = i
    return mapping


def _find_header(rows):
    best = (-1, None, {})
    for idx, row in enumerate(rows[:40]):
        m = _map_header(row)
        score = sum(2 if k in {"description", "quantity", "rate"} else 1 for k in m)
        if score > best[0]: best = (score, idx, m)
    if best[0] >= 5 and "description" in best[2]:
        return best[1], best[2], "Detected column headings"
    width = max((len(r) for r in rows[:40]), default=0)
    if width >= 6: return 0, {"item_no": 0, "description": 1, "unit": 2, "quantity": 3, "rate": 4, "amount": 5}, "Used common six-column BOQ layout; verify import preview"
    if width >= 5: return 0, {"item_no": 0, "description": 1, "unit": 2, "quantity": 3, "rate": 4}, "Used five-column fallback; verify import preview"
    return None, {}, "Could not identify BOQ columns automatically"


def _hidden_columns(ws):
    hidden = set()
    for key, dim in ws.column_dimensions.items():
        if dim.hidden:
            lo = dim.min or column_index_from_string(key); hi = dim.max or lo
            hidden.update(range(lo, hi + 1))
    return hidden


def _font_flags(cell):
    f = cell.font
    return bool(f and f.b), bool(f and f.i), bool(f and f.u and f.u != "none")


def _is_error(v):
    return isinstance(v, str) and v.strip() in ERROR_VALUES


def classify_text_row(desc: str, bold: bool, italic: bool, underline: bool, merged: bool) -> str:
    """Return 'section' | 'parent' | 'text' for a row with no unit/qty/rate/amount."""
    words = len(desc.split())
    if desc.isupper() and words <= 8 and len(desc) > 2: return "section"
    if underline or (bold and words >= 4) or (italic and words >= 3) or merged and (bold or underline or italic): return "parent"
    if bold and words < 4: return "section"
    return "text"


def build_context(rows):
    """Annotate rows with section, parent chain, ditto inheritance and effective description.
    Mutates and returns rows (ordered by sheet/row)."""
    by_sheet = {}
    for r in rows: by_sheet.setdefault(r["sheet"], []).append(r)
    for sheet, lst in by_sheet.items():
        lst.sort(key=lambda r: r["row"])
        section = ""; parents = []; parent_rows = []; prev_eff = ""; prev_kind = None; prev_item_desc = ""
        for i, r in enumerate(lst):
            k = r["kind"]
            if k == "section":
                section = r["description"]; parents = []; parent_rows = []; r["effective_description"] = r["description"]
            elif k == "parent":
                if prev_kind == "parent" and (r["italic"] or r["underline"] or r["bold"]):
                    parents = parents + [r["description"]]; parent_rows = parent_rows + [r["row"]]   # nested parent description
                else:
                    parents = [r["description"]]; parent_rows = [r["row"]]
                r["effective_description"] = " ".join(parents)
            elif k == "text":
                # an unformatted text row: continuation of previous item or an unformatted parent
                nxt = next((x for x in lst[i + 1:] if x["kind"] not in ("blank",)), None)
                words = len(r["description"].split())
                if nxt is not None and nxt["kind"] == "item" and (prev_kind != "item" or words >= 4):
                    r["kind"] = k = "parent"; r["unformatted_parent"] = True
                    if prev_kind != "parent": parents = [r["description"]]; parent_rows = [r["row"]]
                    else: parents = parents + [r["description"]]; parent_rows = parent_rows + [r["row"]]
                    r["effective_description"] = " ".join(parents)
                else:
                    r["effective_description"] = r["description"]
            elif k == "item":
                own = r["description"]; m = DITTO_RE.match(own)
                r["is_ditto"] = bool(m)
                if m:
                    extra = (m.group(2) or "").strip(" ,;:-")
                    base = prev_item_desc or " ".join(parents)
                    r["effective_description"] = (base + (" " + extra if extra else "")).strip()
                    r["ditto_source"] = prev_item_desc
                else:
                    r["effective_description"] = " ".join(parents + [own]).strip()
                prev_item_desc = r["effective_description"]
            else:
                r["effective_description"] = r.get("description", "")
            r["section"] = section; r["parents"] = list(parents); r["parent_text"] = " ".join(parents)
            r["parent_row"] = parent_rows[-1] if parent_rows else None; r["parent_rows"] = list(parent_rows)
            r["norm_effective"] = norm_full(r["effective_description"])
            if k in ("item",) and r["parents"] and not DITTO_RE.match(r["description"]):
                pass
            if r["kind"] != "blank": prev_kind = r["kind"]
    return rows


def _make_row(file_name, sheet, rnum, cells, mapping, flags, extra):
    def get(k):
        i = mapping.get(k)
        return cells[i] if i is not None and i < len(cells) else None
    desc = str(get("description") or "").strip()
    unit = str(get("unit") or "").strip()
    qty, rate, amount = to_num(get("quantity")), to_num(get("rate")), to_num(get("amount"))
    raw = {k: get(k) for k in ("quantity", "rate", "amount")}
    row = {"file": file_name, "sheet": sheet, "row": rnum, "item_no": str(get("item_no") or "").strip(),
           "description": desc, "norm_description": norm(desc), "unit": unit,
           "norm_unit": norm(unit).replace(" ", ""), "quantity": qty, "rate": rate, "amount": amount,
           "raw": raw, "formula_uncached": False, "bold": flags[0], "italic": flags[1], "underline": flags[2],
           "merged": extra.get("merged", False), "hidden_row": extra.get("hidden_row", False),
           "sheet_hidden": extra.get("sheet_hidden", False), "formulas": extra.get("formulas", {}),
           "formula_errors": extra.get("formula_errors", []), "is_ditto": False, "is_allowance": False}
    row["formula_uncached"] = bool(extra.get("formula_uncached"))
    has_data = bool(unit) or qty is not None or rate is not None or amount is not None or any(
        isinstance(v, str) and v.strip() for k, v in raw.items() if v is not None and to_num(v) is None)
    if not desc and not has_data: row["kind"] = "blank"
    elif TOTAL_RE.search(desc) and (amount is not None or qty is None) and not unit and rate is None:
        row["kind"] = "total"
    elif has_data: row["kind"] = "item"
    elif desc: row["kind"] = classify_text_row(desc, *flags, merged=row["merged"])
    else: row["kind"] = "blank"
    if desc.lower() in {"description", "particulars"}: row["kind"] = "header"
    row["is_allowance"] = bool(ALLOWANCE_RE.search(desc)) if row["kind"] == "item" else False
    return row


def _import_sheet(ws, wsv, file_name, hidden_cols, sheet_hidden):
    vrows = list(wsv.iter_rows(values_only=True)); frows = list(ws.iter_rows(values_only=True))
    hidx, mapping, note = _find_header(vrows)
    out = []
    if hidx is None: return out, mapping, note, hidx
    merged_rows = {}
    for rng in ws.merged_cells.ranges:
        if rng.max_col - rng.min_col >= 2:
            for rr in range(rng.min_row, rng.max_row + 1): merged_rows[rr] = (rng.min_col, rng.max_col)
    desc_col = mapping.get("description", 1) + 1
    for ri, vrow in enumerate(vrows):
        rnum = ri + 1
        if ri <= hidx: continue
        frow = frows[ri] if ri < len(frows) else ()
        cells = list(vrow)
        formulas = {}; errors = []; uncached = False
        for k in ("quantity", "rate", "amount"):
            i = mapping.get(k)
            if i is None: continue
            fv = frow[i] if i < len(frow) else None
            if isinstance(fv, str) and fv.startswith("="):
                formulas[k] = fv
                if cells[i] is None: uncached = True
                if _is_error(cells[i]) or "#REF!" in fv: errors.append((k, cells[i] if _is_error(cells[i]) else "#REF!"))
            elif _is_error(fv): errors.append((k, fv))
        # error cached values count as formula errors even w/o formula text
        for k in ("quantity", "rate", "amount"):
            i = mapping.get(k)
            if i is not None and i < len(cells) and _is_error(cells[i]) and not any(e[0] == k for e in errors): errors.append((k, cells[i]))
        dcell = ws.cell(row=rnum, column=desc_col)
        flags = _font_flags(dcell)
        extra = {"merged": rnum in merged_rows and merged_rows[rnum][0] <= desc_col <= merged_rows[rnum][1],
                 "hidden_row": bool(ws.row_dimensions[rnum].hidden), "sheet_hidden": sheet_hidden,
                 "formulas": formulas, "formula_errors": errors, "formula_uncached": uncached}
        clean = [None if _is_error(c) else c for c in cells]
        row = _make_row(file_name, ws.title, rnum, clean, mapping, flags, extra)
        row["col_letters"] = {k: get_column_letter(v + 1) for k, v in mapping.items()}
        out.append(row)
    return out, mapping, note, hidx


def import_boq(path):
    path = Path(path); ext = path.suffix.lower()
    items, rows, logs, warnings, sheets = [], [], [], [], []
    if ext in {".xlsx", ".xlsm"}:
        wb_f = load_workbook(path, data_only=False, read_only=False, keep_vba=(ext == ".xlsm"))
        wb_v = load_workbook(path, data_only=True, read_only=False, keep_vba=(ext == ".xlsm"))
        for ws in wb_f.worksheets:
            wsv = wb_v[ws.title]; sheet_hidden = ws.sheet_state != "visible"
            low = ws.title.lower()
            is_context = any(w in low for w in CONTEXT_WORDS)
            is_summary = any(w in low for w in SUMMARY_WORDS)
            hidden_cols = _hidden_columns(ws)
            hidden_rows = sorted(r for r, d in ws.row_dimensions.items() if d.hidden)
            meta = {"sheet": ws.title, "hidden": sheet_hidden, "state": ws.sheet_state, "included_in_audit": not is_context,
                    "is_summary": is_summary, "hidden_rows": hidden_rows, "hidden_cols": sorted(hidden_cols),
                    "hidden_col_content": {}, "mapping": {}, "formulas": {}}
            if is_context:
                logs.append({"sheet": ws.title, "status": "Skipped by sheet-name rule", "items": 0, "hidden": sheet_hidden,
                             "note": "Cover/preamble/dimension sheet is not treated as a measured BOQ."})
                sheets.append(meta); continue
            # keep every formula cell for link verification (summary sheets and totals)
            for row in ws.iter_rows():
                for c in row:
                    if isinstance(c.value, str) and c.value.startswith("="): meta["formulas"][c.coordinate] = c.value
            # hidden columns holding numbers/formulas
            for ci in hidden_cols:
                hits = []
                for r in range(1, ws.max_row + 1):
                    v = ws.cell(row=r, column=ci).value
                    if v is not None and (isinstance(v, (int, float)) or (isinstance(v, str) and v.startswith("="))): hits.append(r)
                if hits: meta["hidden_col_content"][get_column_letter(ci)] = hits
            srows, mapping, note, hidx = _import_sheet(ws, wsv, path.name, hidden_cols, sheet_hidden)
            meta["mapping"] = {k: get_column_letter(v + 1) for k, v in mapping.items()}
            meta["header_row"] = (hidx + 1) if hidx is not None else None
            meta["values"] = {c.coordinate: c.value for row in wsv.iter_rows() for c in row if c.value is not None} if (is_summary or any(r["kind"] == "total" for r in srows)) else {}
            if not meta["values"]:
                meta["values"] = {c.coordinate: c.value for row in wsv.iter_rows() for c in row if c.value is not None}
            sheets.append(meta)
            for r in srows: r["is_summary_sheet"] = is_summary
            rows.extend(srows)
            cnt = sum(1 for r in srows if r["kind"] == "item")
            logs.append({"sheet": ws.title, "status": "Read" if cnt else "Needs review", "items": cnt, "note": note,
                         "uncached_formula_rows": sum(1 for r in srows if r["formula_uncached"]), "hidden": sheet_hidden,
                         "hidden_rows": len(hidden_rows), "hidden_cols": len(hidden_cols)})
            if (note.startswith("Used") and not is_summary) or hidx is None: warnings.append(f"{ws.title}: {note}")
        wb_f.close(); wb_v.close()
    elif ext in {".xls", ".xml"}:
        raw_sheets = []
        if ext == ".xls":
            import xlrd
            book = xlrd.open_workbook(str(path))
            for sh in book.sheets():
                raw_sheets.append((sh.name, [[sh.cell_value(r, c) for c in range(sh.ncols)] for r in range(sh.nrows)]))
        else:
            import xml.etree.ElementTree as ET
            root = ET.parse(str(path)).getroot(); ns = {"ss": "urn:schemas-microsoft-com:office:spreadsheet"}
            for ws in root.findall(".//ss:Worksheet", ns):
                name = ws.attrib.get("{urn:schemas-microsoft-com:office:spreadsheet}Name", "XML sheet"); rr_list = []
                for rr in ws.findall(".//ss:Table/ss:Row", ns):
                    vals = []
                    for cell in rr.findall("ss:Cell", ns):
                        data = cell.find("ss:Data", ns); vals.append(data.text if data is not None else None)
                    rr_list.append(vals)
                raw_sheets.append((name, rr_list))
        for name, rws in raw_sheets:
            low = name.lower()
            if any(w in low for w in CONTEXT_WORDS):
                logs.append({"sheet": name, "status": "Skipped by sheet-name rule", "items": 0, "note": "Context sheet."}); continue
            hidx, mapping, note = _find_header(rws); srows = []
            if hidx is not None:
                for ri, row in enumerate(rws):
                    if ri <= hidx: continue
                    srows.append(_make_row(path.name, name, ri + 1, list(row), mapping, (False, False, False), {}))
            for r in srows: r["is_summary_sheet"] = any(w in low for w in SUMMARY_WORDS)
            rows.extend(srows)
            cnt = sum(1 for r in srows if r["kind"] == "item")
            sheets.append({"sheet": name, "hidden": False, "state": "visible", "included_in_audit": True, "is_summary": False, "hidden_rows": [], "hidden_cols": [], "hidden_col_content": {}, "mapping": {}, "formulas": {}, "values": {}})
            logs.append({"sheet": name, "status": "Read" if cnt else "Needs review", "items": cnt, "note": note})
    elif ext == ".pdf":
        rows, logs, warnings, sheets = _import_pdf(path)
    else:
        raise ValueError(f"Unsupported file type: {ext}. Supported: XLSX, XLSM, XLS, Excel XML and text-based PDF.")
    build_context(rows)
    for r in rows:
        if r["kind"] == "item" and (r["description"] or r["unit"] or r["quantity"] is not None or r["rate"] is not None or r["amount"] is not None):
            items.append(r)
    # Old contract: items need a description of >=3 chars; keep rows without description in `items` too,
    # so missing-description findings can be raised; the tender engine ignores empty descriptions.
    if not items: warnings.append("No BOQ line items were confidently extracted. Inspect the import log and verify file layout.")
    return {"path": str(path), "file_name": path.name, "items": items, "rows": rows, "logs": logs, "sheets": sheets,
            "warnings": warnings, "item_count": len(items)}


def _import_pdf(path):
    rows, logs, warnings = [], [], []
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path)); text = "\n".join(p.extract_text() or "" for p in reader.pages)
    except Exception as e:
        raise ValueError(f"Could not read PDF text: {e}")
    if not text.strip():
        warnings.append("No selectable text found. This looks like a scanned PDF; OCR is not included in this version, so it cannot be audited.")
    units = {"m", "m2", "m²", "m3", "m³", "kg", "t", "no", "nr", "ea", "item", "ls", "sum", "month", "day", "hr", "%"}
    sheets = []
    for pi, page in enumerate(text.split("\f"), 1):
        count = 0
        for li, line in enumerate(page.splitlines(), 1):
            parts = [p.strip() for p in re.split(r"\s{2,}|\t|\|", line.strip()) if p.strip()]
            if len(parts) < 4: continue
            nums = [(j, to_num(x)) for j, x in enumerate(parts) if to_num(x) is not None]
            if len(nums) < 2: continue
            unit_idx = max((j for j, p in enumerate(parts) if norm(p).replace(" ", "") in units), default=-1)
            if unit_idx < 0: continue
            before = [p for p in parts[:unit_idx] if not re.fullmatch(r"[A-Z0-9./-]+", p)]
            desc = " ".join(before)
            if len(desc) < 4: continue
            g = lambda k: parts[unit_idx + k] if unit_idx + k < len(parts) else None
            sheet = f"PDF page {pi}"
            row = {"file": path.name, "sheet": sheet, "row": li, "item_no": "", "description": desc, "norm_description": norm(desc),
                   "unit": parts[unit_idx], "norm_unit": norm(parts[unit_idx]).replace(" ", ""), "quantity": to_num(g(1)), "rate": to_num(g(2)),
                   "amount": to_num(g(3)), "raw": {"quantity": g(1), "rate": g(2), "amount": g(3)}, "formula_uncached": False,
                   "bold": False, "italic": False, "underline": False, "merged": False, "hidden_row": False, "sheet_hidden": False,
                   "formulas": {}, "formula_errors": [], "is_ditto": False, "is_allowance": bool(ALLOWANCE_RE.search(desc)), "kind": "item", "is_summary_sheet": False}
            rows.append(row); count += 1
        logs.append({"sheet": f"PDF page {pi}", "status": "Read" if count else "Needs review", "items": count, "note": "Heuristic PDF text extraction; verify against original page."})
        sheets.append({"sheet": f"PDF page {pi}", "hidden": False, "state": "visible", "included_in_audit": True, "is_summary": False, "hidden_rows": [], "hidden_cols": [], "hidden_col_content": {}, "mapping": {}, "formulas": {}, "values": {}})
    return rows, logs, warnings, sheets
