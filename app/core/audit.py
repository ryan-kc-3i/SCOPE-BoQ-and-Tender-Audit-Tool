"""SCOPE BOQ audit engine (v6): exactly five finding categories.

Miscalculation | Rate Discrepancy | Description Discrepancy | Missing Items | Review Warnings
Findings only: nothing is emitted for items that pass. Rate-outlier screening is NOT part of the
standalone audit (it lives in Tender Evaluation).
"""
from __future__ import annotations
import re
from pathlib import Path
from collections import defaultdict
from difflib import SequenceMatcher
from .importer import import_boq, norm, norm_full, to_num
from .classify import classify_item, classify_section
from . import descriptions as D, smm, relationships, completeness, drawings as drw

CATEGORIES = ["Miscalculation", "Rate Discrepancy", "Description Discrepancy", "Missing Items", "Review Warnings"]
SEV_ORDER = {"High": 0, "Medium": 1, "Low": 2}
LUMP = {"item", "sum", "ls", "lumpsum", "lump", "pc", "ps"}
REF_RE = re.compile(r"(?<![A-Za-z0-9_])(?:(?:'([^']+)'|([A-Za-z_][A-Za-z0-9_.]*))!)?\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?(?![A-Za-z0-9_(])")
LOC_TOKENS = re.compile(r"\b(ground|first|second|third|fourth|fifth|basement|roof|mezzanine|typical|upper|lower|floor|level|block|building|house|wing|tower|[a-z]\s?block)\b|\b\d+(?:st|nd|rd|th)\b", re.I)


def _fmt(n):
    return f"{n:,.2f}"

def refs(formula):
    out = []
    for m in REF_RE.finditer(formula or ""):
        sh = m.group(1) or m.group(2)
        out.append({"sheet": sh, "col": m.group(3), "row": int(m.group(4)), "col2": m.group(5), "row2": int(m.group(6)) if m.group(6) else None})
    return out

def value_of(r):
    if r.get("amount") is not None: return r["amount"]
    if r.get("quantity") is not None and r.get("rate") is not None: return r["quantity"] * r["rate"]
    return None

def _text_in(raw):
    return isinstance(raw, str) and raw.strip().lower().rstrip(".") in {"incl", "included", "inc", "nil", "n/a", "na", "by others", "rate only", "r/o", "-", "--", "in rates"}

class Auditor:
    def __init__(self, imported, drawings=None, progress=None, use_legacy_checklist=False):
        self.use_legacy_checklist = use_legacy_checklist
        self.imp = imported; self.rows = imported["rows"]; self.sheets = {s["sheet"]: s for s in imported["sheets"]}
        self.file = imported["file_name"]; self.findings = []; self.progress = progress or (lambda msg, pct: None)
        self.drawings = drawings or []
        self.by_loc = {(r["sheet"], r["row"]): r for r in self.rows}
        self.items = [r for r in self.rows if r["kind"] == "item" and not r.get("is_summary_sheet")]
        for r in self.rows:
            if r["kind"] == "item":
                wt, c, why = classify_item(r["description"], r.get("parent_text", ""), r.get("section", ""), r.get("unit", ""))
                r["work_type"], r["wt_conf"], r["wt_why"] = wt, c, why
        self.unpriced = self._is_unpriced()

    # ---------- helpers
    def add(self, sev, cat, row, title, why, check, reference="", related=None, impact=0.0, sheet=None, rownum=None, internal=None):
        sheet_name = sheet if sheet is not None else (row or {}).get("sheet", "")
        meta = self.sheets.get(sheet_name, {})
        f = {"severity": sev, "category": cat, "workbook": self.file, "sheet": sheet_name,
             "row": rownum if rownum is not None else ((row or {}).get("row", "")), "item_no": (row or {}).get("item_no", ""),
             "description": (row or {}).get("description", ""), "title": title, "why": why, "check": check, "reference": reference,
             "related": None, "hidden_sheet": bool(meta.get("hidden")), "financial_impact": round(float(impact or 0), 2), "internal": internal or {}}
        if related is not None:
            f["related"] = {"sheet": related.get("sheet", ""), "row": related.get("row", ""), "description": related.get("description", "")}
        f["location"] = f"{self.file} \u203a {sheet_name} \u203a row {f['row']}" if f["row"] != "" else f"{self.file} \u203a {sheet_name}"
        # legacy aliases keep older callers working
        f["evidence"] = why; f["action"] = check
        self.findings.append(f); return f

    def _is_unpriced(self):
        meas = [r for r in self.items if r.get("unit") and (r["unit"].lower().replace(" ", "") not in LUMP)]
        if len(meas) < 3: return False
        priced = sum(1 for r in meas if r.get("rate") is not None or r.get("amount") is not None)
        return priced / len(meas) < 0.05

    # ---------- A. Miscalculation
    def check_items(self):
        sheet_formula_share = {}
        for sh in {r["sheet"] for r in self.items}:
            rr = [r for r in self.items if r["sheet"] == sh and r.get("amount") is not None]
            sheet_formula_share[sh] = (sum(1 for r in rr if "amount" in r["formulas"]) / len(rr)) if rr else 0
        for r in self.items:
            q, rt, a = r.get("quantity"), r.get("rate"), r.get("amount")
            unit = (r.get("unit") or "").lower().replace(" ", "")
            lump = unit in LUMP or r.get("is_allowance")
            where = f"sheet \u201c{r['sheet']}\u201d, row {r['row']}"
            for k, val in r.get("formula_errors", []):
                self.add("High", "Miscalculation", r, f"Broken formula in {k} cell", f"The {k} cell at {where} contains an Excel error ({val}) or a reference that no longer exists, so the item cannot be priced or totalled reliably.", f"Open the original workbook, inspect the {k} formula in {r.get('col_letters', {}).get(k, '')}{r['row']} and restore the correct reference.")
            if r.get("formula_uncached"):
                self.add("High", "Miscalculation", r, "Formula result not saved", "A quantity, rate or amount contains a formula whose calculated result was never saved in the file, so SCOPE cannot read the value.", "Open a copy in Excel, set calculation to Automatic, press Ctrl+Alt+F9, save and audit again.")
            if r.get("sheet_hidden") or True:
                pass
            if not self.unpriced:
                rate_txt = _text_in(r["raw"].get("rate")); amt_txt = _text_in(r["raw"].get("amount"))
                if not lump and unit:
                    miss = []
                    if q is None and not _text_in(r["raw"].get("quantity")): miss.append("quantity")
                    if rt is None and not rate_txt and a is None: miss.append("rate")
                    elif rt is None and not rate_txt: miss.append("rate")
                    if a is None and not amt_txt and not (q is None and rt is None): miss.append("amount")
                    if set(miss) == {"quantity", "rate"} and a is None: miss = ["quantity", "rate", "amount"]
                    if len(miss) == 3:
                        self.add("High", "Miscalculation", r, "Quantity, rate and amount all blank", f"The measured item at {where} has a unit ({r['unit']}) but no quantity, rate or amount.", "Check whether the item was left unmeasured and unpriced, or whether it should be a heading or a note.")
                    else:
                        if "quantity" in miss: self.add("Medium", "Miscalculation", r, "Missing quantity", f"The item at {where} has a rate/amount but no quantity in the quantity column.", "Enter the measured quantity or confirm that the item is deliberately a rate-only or lump-sum item.")
                        if "rate" in miss: self.add("High", "Miscalculation", r, "Missing rate", f"The item at {where} has a quantity but the rate cell is empty, so the amount cannot be verified.", "Enter the rate, or write \u2018Included\u2019 if the price is deliberately carried in another item.")
                        if "amount" in miss: self.add("High", "Miscalculation", r, "Missing amount", f"The item at {where} has a quantity and rate but no amount, so the item will not carry into the section total.", "Insert the quantity \u00d7 rate extension.")
                elif r.get("is_allowance") and a is None and rt is None and q is None and not amt_txt:
                    self.add("High", "Miscalculation", r, "Missing amount on allowance", f"The allowance item at {where} carries no sum.", "Enter the provisional / prime-cost / lump-sum amount.")
                if q is not None and rt is not None and rt == 0 and q != 0 and not rate_txt and not lump:
                    self.add("High", "Miscalculation", r, "Rate is zero", f"The item at {where} has a quantity of {q:g} but a zero rate.", "Enter the rate, or write \u2018Included\u2019 if intentional.")
            if q is not None and rt is not None and a is not None:
                exp = q * rt; diff = a - exp
                tol = max(0.05, abs(q) * 0.005 + 0.01)
                if abs(diff) > tol:
                    self.add("High", "Miscalculation", r, "Amount does not equal quantity \u00d7 rate", f"{q:g} \u00d7 {_fmt(rt)} = {_fmt(exp)}, but the amount recorded at {where} is {_fmt(a)} (difference {_fmt(diff)}).", "Check the quantity, rate and amount cells and the amount formula.", impact=abs(diff))
            # --- formula integrity
            fa = r["formulas"].get("amount")
            cl = r.get("col_letters", {})
            if fa:
                m = re.fullmatch(r"=\s*\$?([A-Z]+)\$?(\d+)\s*\*\s*\$?([A-Z]+)\$?(\d+)\s*", fa)
                if m and cl.get("quantity") and cl.get("rate"):
                    c1, r1, c2, r2 = m.group(1), int(m.group(2)), m.group(3), int(m.group(4))
                    if r1 != r["row"] or r2 != r["row"]:
                        tgt = self.by_loc.get((r["sheet"], r1 if r1 != r["row"] else r2))
                        extra = f" (it points to row {r1 if r1 != r['row'] else r2}, \u201c{(tgt or {}).get('description', '')[:60]}\u201d)" if tgt else ""
                        self.add("High", "Miscalculation", r, "Amount formula uses cells from another row", f"The amount formula {fa} at {where} does not multiply this row\u2019s own quantity and rate{extra}.", f"Correct the formula so it reads ={cl['quantity']}{r['row']}*{cl['rate']}{r['row']}.")
                    elif {c1, c2} != {cl["quantity"], cl["rate"]}:
                        self.add("High", "Miscalculation", r, "Amount formula uses wrong columns", f"The amount formula {fa} at {where} multiplies columns {c1} and {c2}, not the quantity ({cl['quantity']}) and rate ({cl['rate']}) columns.", f"Correct the formula to ={cl['quantity']}{r['row']}*{cl['rate']}{r['row']}.")
            elif a is not None and q is not None and rt is not None and sheet_formula_share.get(r["sheet"], 0) >= 0.6 and not lump:
                self.add("Low", "Miscalculation", r, "Amount typed in instead of calculated", f"Most amounts on sheet \u201c{r['sheet']}\u201d are formulas, but the amount at row {r['row']} is a typed number, so it will not update if the quantity or rate changes.", "Replace the typed value with the quantity \u00d7 rate formula.")
            for k in ("rate", "quantity"):
                fk = r["formulas"].get(k)
                if not fk: continue
                for ref in refs(fk):
                    tsheet = ref["sheet"] or r["sheet"]; tr = self.by_loc.get((tsheet, ref["row"]))
                    if tr is None or tr is r: continue
                    if tr["kind"] == "item" and not tr.get("is_summary_sheet"):
                        sim = SequenceMatcher(None, norm_full(r.get("effective_description", "")), norm_full(tr.get("effective_description", ""))).ratio()
                        if sim < 0.55 and not tr.get("is_ditto"):
                            self.add("High" if k == "rate" else "Medium", "Miscalculation", r, f"Linked {k} belongs to a different item",
                                     f"The {k} at {where} is linked to {tsheet}, row {ref['row']} (\u201c{tr['description'][:70]}\u201d), which has an unrelated description.",
                                     f"Check that the {k} link points to the intended item.", related=tr)
                    elif tr["kind"] in ("text", "parent", "section", "blank"):
                        self.add("High", "Miscalculation", r, f"Linked {k} points to a non-item row", f"The {k} at {where} is linked to {tsheet}, row {ref['row']}, which is a heading or empty row.", f"Re-link the {k} to the correct cell.", related=tr)
        # empty-description rows carrying data
    def check_totals(self):
        for sheet, meta in self.sheets.items():
            if not meta.get("included_in_audit", True): continue
            rows = sorted([r for r in self.rows if r["sheet"] == sheet], key=lambda r: r["row"])
            block, block_tot, last_cf = [], [], None
            for r in rows:
                if r["kind"] == "item" and not r.get("is_summary_sheet"): block.append(r)
                elif r["kind"] == "item" and r.get("is_summary_sheet"): block.append(r)
                elif r["kind"] == "total" and r.get("amount") is not None:
                    low = r["description"].lower()
                    if re.search(r"brought forward|b/f", low) and last_cf is not None:
                        if abs(r["amount"] - last_cf["amount"]) > 0.5:
                            self.add("High", "Miscalculation", r, "Brought-forward amount differs from carried-forward amount", f"The amount brought forward at row {r['row']} ({_fmt(r['amount'])}) does not equal the amount carried forward at row {last_cf['row']} ({_fmt(last_cf['amount'])}).", "Correct the carried-forward / brought-forward link.", related=last_cf, impact=abs(r['amount'] - last_cf['amount']))
                        continue
                    if re.search(r"carried (?:forward|to)|c/f", low): last_cf = r
                    vals = [value_of(x) or 0 for x in block]
                    if block:
                        expected = sum(vals); label = "subtotal"; members = block
                    elif block_tot:
                        expected = sum(t["amount"] for t in block_tot); label = "grand total"; members = block_tot
                    else:
                        continue
                    diff = r["amount"] - expected
                    if abs(diff) > max(0.5, abs(expected) * 0.0001):
                        self.add("High", "Miscalculation", r, f"Incorrect {label}", f"The {label} at sheet \u201c{sheet}\u201d, row {r['row']} is {_fmt(r['amount'])}, but the {len(members)} lines it should add up total {_fmt(expected)} (difference {_fmt(diff)}).", "Check the SUM range and that every item in the section is included.", impact=abs(diff))
                    f = r["formulas"].get("amount")
                    if f and block:
                        m = re.search(r"SUM\(\s*\$?([A-Z]+)\$?(\d+)\s*:\s*\$?([A-Z]+)\$?(\d+)\s*\)", f, re.I)
                        if m:
                            lo, hi = sorted((int(m.group(2)), int(m.group(4)))); in_range = lambda x: lo <= x["row"] <= hi
                            omitted = [x for x in block if not in_range(x) and (x.get("amount") is not None)]
                            if omitted:
                                self.add("High", "Miscalculation", r, "Total formula omits items", f"The SUM at row {r['row']} ({f}) does not include {'row' if len(omitted) == 1 else 'rows'} {', '.join(str(x['row']) for x in omitted[:8])}{'\u2026' if len(omitted) > 8 else ''} of the section.", "Extend the SUM range to cover every item in the section.", related=omitted[0], impact=sum(abs(value_of(x) or 0) for x in omitted))
                    block_tot.append(r) if block else None
                    if block: block = []
                    else: block_tot = []
                # keep hidden-row detection separate
    def check_summary_links(self):
        for sheet, meta in self.sheets.items():
            if not meta.get("is_summary"): continue
            for coord, f in meta.get("formulas", {}).items():
                m = re.match(r"([A-Z]+)(\d+)", coord); col, rn = m.group(1), int(m.group(2))
                srow = self.by_loc.get((sheet, rn))
                if srow is None or col != meta["mapping"].get("amount"): continue
                label = srow.get("description", "")
                for ref in refs(f):
                    if not ref["sheet"] or ref["sheet"] == sheet: continue
                    tmeta = self.sheets.get(ref["sheet"])
                    if tmeta is None: continue
                    tr = self.by_loc.get((ref["sheet"], ref["row"]))
                    where = f"summary sheet \u201c{sheet}\u201d, row {rn}"
                    if tr is None or tr["kind"] not in ("total", "item"):
                        self.add("High", "Miscalculation", srow, "Summary links to a cell that is not a total", f"The summary entry at {where} links to {ref['sheet']}!{ref['col']}{ref['row']}, which is empty or a heading rather than a section total.", "Re-link the summary entry to the correct section total.")
                    elif tr["kind"] == "item":
                        self.add("High", "Miscalculation", srow, "Summary links to an individual item instead of a section total", f"The summary entry at {where} links to {ref['sheet']}!{ref['col']}{ref['row']} (\u201c{tr['description'][:70]}\u201d), a single item, not the section subtotal.", "Link the summary to the section total cell.", related=tr)
                    else:
                        if tmeta["mapping"].get("amount") and ref["col"] != tmeta["mapping"]["amount"]:
                            self.add("High", "Miscalculation", srow, "Summary links to the wrong column", f"The summary entry at {where} links to column {ref['col']} of \u201c{ref['sheet']}\u201d, but amounts are held in column {tmeta['mapping']['amount']}.", "Re-link to the amount column.", related=tr)
                        toks = lambda s: {t for t in norm(s).split() if len(t) > 3} - {"total", "summary", "bill", "carried", "collection"}
                        if label and toks(label) and not (toks(label) & (toks(ref["sheet"]) | toks(tr.get("description", "")) | toks(tr.get("section", "")))) and not re.search(r"\d", label):
                            self.add("Medium", "Miscalculation", srow, "Summary entry may link to an unrelated section", f"The summary entry \u201c{label}\u201d at {where} links to \u201c{ref['sheet']}\u201d, whose name and total do not appear related to the label.", "Confirm that the summary entry points to the intended section total.", related=tr)
                        sv = srow.get("amount"); tv = tr.get("amount")
                        if sv is not None and tv is not None and abs(sv - tv) > 0.5 and not re.search(r"[+*/-]", f.replace("'", "")[1:]):
                            self.add("High", "Miscalculation", srow, "Summary amount differs from the section total it links to", f"The summary shows {_fmt(sv)} but the section total on \u201c{ref['sheet']}\u201d is {_fmt(tv)}.", "Recalculate the workbook and check the link.", related=tr, impact=abs(sv - tv))

    def check_hidden_content(self):
        for sheet, meta in self.sheets.items():
            if not meta.get("included_in_audit", True): continue
            hrows = [self.by_loc[(sheet, r)] for r in meta.get("hidden_rows", []) if (sheet, r) in self.by_loc and self.by_loc[(sheet, r)]["kind"] in ("item", "total") and (self.by_loc[(sheet, r)].get("amount") is not None or self.by_loc[(sheet, r)].get("quantity") is not None)]
            for r in hrows:
                self.add("Medium", "Miscalculation", r, "Hidden row containing quantities or amounts", f"Row {r['row']} on sheet \u201c{sheet}\u201d is hidden but holds quantities or amounts that {'feed the totals' if r.get('amount') is not None else 'may affect pricing'}. Hidden content is not necessarily improper, but it cannot be seen by a reader of the bill.", "Unhide the row and confirm the item belongs in the BOQ; remove it or make it visible.", impact=abs(value_of(r) or 0))
            for col, hits in meta.get("hidden_col_content", {}).items():
                first = self.by_loc.get((sheet, hits[0]))
                self.add("Medium", "Miscalculation", first, f"Hidden column {col} containing numbers or formulas", f"Column {col} on sheet \u201c{sheet}\u201d is hidden and holds {len(hits)} numeric or formula cell(s), starting at row {hits[0]}{' (rows ' + ', '.join(map(str, hits[:6])) + ('\u2026' if len(hits) > 6 else '') + ')' if len(hits) > 1 else ''}. This may be legitimate working, but calculations feeding the bill are hidden from the reader.", "Unhide the column and inspect the calculations.", sheet=sheet, rownum=hits[0])

    # ---------- B. Rate discrepancy
    def check_rates(self):
        def key(r):
            e = norm_full(LOC_TOKENS.sub(" ", r.get("effective_description", "")))
            return re.sub(r"\s+", " ", e).strip()
        cand = [r for r in self.items if r.get("rate") and r["rate"] > 0 and not r.get("is_allowance") and r.get("unit") and r.get("wt_conf", 0) >= 0.0 and len(r.get("effective_description", "")) > 8]
        buckets = defaultdict(list)
        for r in cand:
            digits = tuple(sorted(re.findall(r"\d+(?:[.,]\d+)?", key(r))))
            buckets[(r["norm_unit"], r["work_type"], digits)].append(r)
        seen = set()
        for grp in buckets.values():
            if len(grp) < 2: continue
            clusters = []
            for r in grp:
                for c in clusters:
                    if SequenceMatcher(None, key(c[0]), key(r)).ratio() >= 0.96: c.append(r); break
                else: clusters.append([r])
            for c in clusters:
                if len(c) < 2: continue
                rates = sorted(x["rate"] for x in c); ref_rate = rates[len(rates) // 2]
                ref = next(x for x in c if x["rate"] == ref_rate)
                for x in c:
                    if x is ref or abs(x["rate"] - ref_rate) / ref_rate <= 0.10: continue
                    pair = tuple(sorted([(x["sheet"], x["row"]), (ref["sheet"], ref["row"])]))
                    if pair in seen: continue
                    seen.add(pair)
                    self.add("Medium", "Rate Discrepancy", x, "Same work priced at different rates",
                             f"The item at sheet \u201c{x['sheet']}\u201d, row {x['row']} is priced at {_fmt(x['rate'])} per {x['unit']}, but the equivalent item at sheet \u201c{ref['sheet']}\u201d, row {ref['row']} is priced at {_fmt(ref['rate'])}. Both have the same description, specification and unit once their locations are ignored.",
                             "Confirm whether a genuine difference in location, access or scope justifies the different rates; otherwise align the rates.", related=ref, impact=abs(x["rate"] - ref_rate) * abs(x.get("quantity") or 0))

    # ---------- C. Description discrepancy
    def check_descriptions(self):
        buckets = defaultdict(list)
        for r in self.items:
            if r.get("is_summary_sheet") or r.get("is_ditto"): continue
            res = D.assess(r.get("effective_description", ""), r["description"], r.get("parent_text", ""), r["work_type"], r["wt_conf"], r.get("unit", ""), r.get("is_allowance", False), r.get("is_ditto", False))
            if not res: continue
            # parent-driven findings are raised once at the parent when several children share them
            if r.get("parent_row") and res["label"].startswith("Description lacks"):
                buckets[(r["sheet"], r["parent_row"], tuple(res["missing"]))].append((r, res))
            else:
                self._desc_finding(r, res)
        for (sheet, prow, miss), lst in buckets.items():
            if len(lst) >= 2:
                parent = self.by_loc.get((sheet, prow)) or lst[0][0]
                r0, res = lst[0]
                need = ", ".join(D.NICE.get(k, k) for k in miss)
                ch = ", ".join(str(r["row"]) for r, _ in lst[:8]) + ("\u2026" if len(lst) > 8 else "")
                self.add(res["severity"], "Description Discrepancy", parent, "Parent description lacks information a contractor needs",
                         f"The parent heading at sheet \u201c{sheet}\u201d, row {prow} applies to {len(lst)} items beneath it (rows {ch}), but neither the heading nor the items state {need}. The finding is raised once here rather than on every child.",
                         f"Add {need} to the parent heading, or reference the specification clause or drawing that defines it.", related=r0)
            else:
                for r, res in lst: self._desc_finding(r, res)
        # duplicates
        groups = defaultdict(list)
        for r in self.items:
            if r.get("is_ditto") or r.get("is_summary_sheet") or len(r.get("effective_description", "")) < 12: continue
            groups[(r["sheet"], r["norm_unit"], norm_full(r["effective_description"]))].append(r)
        done = set()
        for g in groups.values():
            for i, a in enumerate(g):
                for b in g[i + 1:]:
                    if (a["sheet"], a["row"], b["row"]) in done: continue
                    done.add((a["sheet"], a["row"], b["row"]))
                    self.add("Medium", "Description Discrepancy", b, "Duplicate item",
                             f"Sheet: {b['sheet']}, row {b['row']} duplicates sheet: {a['sheet']}, row {a['row']}: the full description (including its parent heading), the unit and the specification are identical.",
                             "Confirm these are separate locations or scopes and that the quantity has not been measured twice; otherwise delete one item or merge the quantities.", related=a)

    def _desc_finding(self, r, res):
        self.add(res["severity"], "Description Discrepancy", r, res["label"], res["explanation"], res["check"])

    # ---------- D. Missing items
    def check_missing(self):
        missing, discs, scores = completeness.baseline_missing(self.items)
        self.disciplines = discs
        for m in missing:
            el = m["element"]
            self.add(m["severity"], "Missing Items", None, f"Expected element not found: {el['name']}",
                     f"The BOQ appears to be a {', '.join(d.lower() for d in discs)} bill and contains related work, but nothing in it describes {el['name'].lower()}. This is a baseline check, not a complete list: project-specific items are never penalised.",
                     f"Confirm whether {el['name'].lower()} is deliberately excluded, included inside another item, or has been omitted.", sheet="(whole BOQ)", rownum="")
        legacy = completeness.checklist_missing(self.items, [s for s in self.sheets if self.sheets[s].get("included_in_audit")]) if self.use_legacy_checklist else []
        for c in legacy:
            if c["entry"] is None:
                self.add("Low", "Missing Items", None, "More checklist items not matched", f"{c['overflow']} further mandatory checklist entries for \u201c{c['sheet']}\u201d were not matched and are not listed individually.", "Review the master checklist for this section.", sheet=c["sheet"], rownum="")
                continue
            e = c["entry"]
            self.add("Low", "Missing Items", None, f"Checklist item not found: {e['description'][:90]}", f"The mandatory checklist entry {e.get('reference_id', '')} for \u201c{c['sheet']}\u201d does not appear to be covered by any item on that sheet.", "Check whether the work is measured elsewhere, included in another item, or omitted.", sheet=c["sheet"], rownum="")
        if self.drawings:
            for gap in drw.compare_with_boq(self.drawings, self.items):
                d = gap["drawing"]; ctx = ", ".join(x for x in [d["building"], d["level"], d["drawing_type"]] if x)
                if gap["kind"] == "absent":
                    self.add("Medium", "Missing Items", None, f"Drawing label without a BOQ item: {gap['element']}", f"Drawing {d['reference'] or d['file']} ({ctx or 'details not detected'}) labels {gap['element'].lower()}, but no BOQ item describes it. Matching is by text labels only, so this needs human review.", "Check the drawing against the BOQ and add the missing item if it is part of the works.", sheet="(whole BOQ)", rownum="")
                else:
                    self.add("Low", "Missing Items", None, f"Drawing label not found on the matching BOQ level: {gap['element']}", f"Drawing {d['reference'] or d['file']} ({ctx}) labels {gap['element'].lower()}, but the BOQ only describes it on sheet \u201c{gap['sheet']}\u201d, not on the sheet for {d['level']}. Text-label matching only; human review required.", "Confirm that the element is measured for this level.", sheet=gap["sheet"], rownum="")

    # ---------- E. Review warnings
    def check_review(self):
        for sheet, meta in self.sheets.items():
            if meta.get("hidden"):
                n = sum(1 for r in self.rows if r["sheet"] == sheet and r["kind"] == "item")
                inc = meta.get("included_in_audit", True)
                self.add("Medium", "Review Warnings", None, "Hidden worksheet", f"Worksheet \u201c{sheet}\u201d is hidden. It {'was included in this audit' if inc else 'was NOT included in this audit (cover/preamble sheet)'} and contains {n} measured item(s); findings on it are marked \u2018hidden sheet\u2019. Hidden sheets are not necessarily improper but cannot be seen by a reader of the workbook.", "Unhide the worksheet and confirm that its content belongs in the BOQ.", sheet=sheet, rownum="")
        if self.unpriced:
            self.add("Low", "Review Warnings", None, "BOQ appears to be unpriced", "Almost no rates or amounts were found, so the BOQ looks like a blank (unpriced) bill. Rate and amount checks were skipped to avoid flooding the report.", "Audit the priced version, or ignore this notice for a pre-tender BOQ.", sheet="(whole BOQ)", rownum="")
        for r in self.items:
            if r.get("is_summary_sheet"): continue
            if r.get("quantity") is not None and r["quantity"] < 0 or r.get("rate") is not None and r["rate"] < 0:
                self.add("Medium", "Review Warnings", r, "Negative quantity or rate", f"The item at sheet \u201c{r['sheet']}\u201d, row {r['row']} has a negative {'quantity' if (r.get('quantity') or 0) < 0 else 'rate'}. This may be a deliberate deduction or credit.", "Confirm that the sign is intended and that the description says it is an omission/credit.")
            for w in smm.check_row(r, r.get("work_type", "GENERAL"), text_only=False):
                if w["rule"] == "AAQS-CONC-INCLUDES" and False: continue
                self.add("Medium", "Review Warnings", r, w["title"], w["why"], w["check"], reference=w["reference"])
            if r.get("unformatted_parent") is None: pass
        for r in self.rows:
            if r["kind"] in ("parent", "section") and not r.get("is_summary_sheet"):
                for w in smm.check_row({"description": r["description"], "effective_description": r["description"], "unit": "m3"}, "CONCRETE", text_only=True):
                    self.add("Medium", "Review Warnings", r, w["title"], w["why"], w["check"], reference=w["reference"])
        for r in self.rows:
            if r["kind"] == "parent" and r.get("unformatted_parent") and any(x["kind"] == "item" and x.get("parent_row") == r["row"] for x in self.rows if x["sheet"] == r["sheet"]):
                self.add("Low", "Review Warnings", r, "Parent heading not underlined", f"The heading at sheet \u201c{r['sheet']}\u201d, row {r['row']} behaves as a parent description for the items beneath it (it has no unit, quantity or rate) but is not underlined.", "Underline the heading so readers can see that it applies to the items beneath it.")
        for w in relationships.evaluate(self.items):
            a, b = w["a"], w["b"]
            loc = lambda r, role: f"{role}, Sheet: {r['sheet']}, Row {r['row']}"
            self.add("Medium" if w["_internal_deviation"] > 0.5 else "Low", "Review Warnings", a, "Quantity relationship discrepancy",
                     f"{loc(a, w['role_a'])}; {loc(b, w['role_b'])}. Review the relationship between these quantities for accuracy.",
                     "Review the relationship between these quantities for accuracy.", related=b, internal={"relation": w["relation"], "deviation": w["_internal_deviation"]})
        SECTION_OK = {"CONCRETE": {"CONCRETE", "FORMWORK", "REINFORCEMENT"}, "MASONRY": {"MASONRY", "WATERPROOFING"}, "EXCAVATION": {"EXCAVATION", "FILLING"}, "FILLING": {"FILLING", "EXCAVATION"}, "ROOFING": {"ROOFING", "WATERPROOFING", "METALWORK", "JOINERY", "PLUMBING", "PAINTING"}, "FORMWORK": {"FORMWORK"}, "REINFORCEMENT": {"REINFORCEMENT"}, "WATERPROOFING": {"WATERPROOFING"},
                      "PAINTING": {"PAINTING", "PLASTERING", "CEILING", "FLOOR_WALL_FINISH"}, "PLASTERING": {"PLASTERING", "PAINTING", "FLOOR_WALL_FINISH", "CEILING"}, "FLOOR_WALL_FINISH": {"FLOOR_WALL_FINISH", "PLASTERING", "PAINTING", "CEILING"}, "CEILING": {"CEILING", "PAINTING", "PLASTERING"}}
        NAMES = {"EXCAVATION": "Earthworks / Excavation", "FILLING": "Earthworks / Filling", "CONCRETE": "Concrete work", "FORMWORK": "Concrete work (formwork)", "REINFORCEMENT": "Concrete work (reinforcement)", "MASONRY": "Masonry / Blockwork", "WATERPROOFING": "Waterproofing", "ROOFING": "Roofing", "PLASTERING": "Plastering / Screeds", "PAINTING": "Painting and decoration", "DOORS": "Doors and joinery", "WINDOWS": "Windows and glazing"}
        for r in self.items:
            if r.get("is_summary_sheet") or r.get("is_ditto") or r["wt_conf"] < 0.7 or r["work_type"] in ("GENERAL", "PRELIMINARIES"): continue
            sec = classify_section(r.get("section", ""))
            if not sec or sec not in SECTION_OK: continue
            if r["work_type"] not in SECTION_OK[sec]:
                self.add("Low", "Review Warnings", r, "Item may be under the wrong BOQ section", f"The item at sheet \u201c{r['sheet']}\u201d, row {r['row']} reads as {r['work_type'].replace('_', ' ').lower()} work but sits under the section \u201c{r['section']}\u201d. Suggested section: {NAMES.get(r['work_type'], r['work_type'].replace('_', ' ').title())}.", "Confirm the item is in the right trade section, or move it.")

    # ---------- run
    def run(self):
        steps = [("Checking arithmetic and formulas", self.check_items, 25), ("Verifying subtotals and totals", self.check_totals, 40),
                 ("Verifying summary links", self.check_summary_links, 48), ("Inspecting hidden content", self.check_hidden_content, 54),
                 ("Comparing rates for equivalent items", self.check_rates, 66), ("Assessing descriptions", self.check_descriptions, 78),
                 ("Checking completeness", self.check_missing, 88), ("Reviewing measurement rules and relationships", self.check_review, 96)]
        for msg, fn, pct in steps:
            self.progress(msg, pct); fn()
        self.findings.sort(key=lambda f: (CATEGORIES.index(f["category"]), SEV_ORDER[f["severity"]], f["sheet"], f["row"] if isinstance(f["row"], int) else 0))
        for i, f in enumerate(self.findings, 1): f["id"] = f"F{i:04d}"
        return self.findings


def run_audit(path, currency="RWF", drawings=None, progress=None, checklist_enabled=False):
    prog = progress or (lambda m, p: None)
    prog("Reading the BOQ (original file is never modified)", 5)
    imported = import_boq(path)
    drawing_info = []
    for i, dp in enumerate(drawings or []):
        prog(f"Reading drawing {Path(dp).name}", 8 + i); drawing_info.append(drw.analyse_drawing(dp))
    prog("Classifying items and reading headings", 15)
    au = Auditor(imported, drawing_info, prog, use_legacy_checklist=checklist_enabled)
    findings = au.run()
    hidden = [{"sheet": s["sheet"], "included": s.get("included_in_audit", True), "findings": sum(1 for f in findings if f["sheet"] == s["sheet"])} for s in imported["sheets"] if s.get("hidden")]
    counts = {c: sum(f["category"] == c for f in findings) for c in CATEGORIES}
    summary = {"file": Path(path).name, "items": len(imported["items"]), "findings": len(findings), "high": sum(f["severity"] == "High" for f in findings),
               "medium": sum(f["severity"] == "Medium" for f in findings), "low": sum(f["severity"] == "Low" for f in findings), "by_category": counts,
               "hidden_sheets": [h["sheet"] for h in hidden], "disciplines": getattr(au, "disciplines", []), "drawings": len(drawing_info)}
    prog("Audit complete", 100)
    return {"summary": summary, "import": imported, "findings": findings, "currency": currency, "hidden_sheets": hidden, "drawings": drawing_info}
