"""Tender Evaluation extras (v6): completeness per bidder, outliers, unbalanced pricing, commercial review,
bid normalisation, cost-driver reconciliation and risk register.
All indicators are investigation prompts, never findings of misconduct, and none decides contract award."""
from __future__ import annotations
import re
from statistics import median
from difflib import SequenceMatcher
from .importer import norm_full

COMMERCIAL_TERMS = re.compile(r"\b(qualification|qualified|exclusion|excluded|excluding|deviation|alternative|discount|rebate|vat|tax|validity|valid for|provisional sum|prime cost|escalation|fluctuation|retention|advance payment|payment terms|liquidated|insurance|bond|guarantee|subject to|conditional)\w*", re.I)
LIMITATIONS = ("SCOPE supports tender evaluation but does not decide contract award. It does not determine bidder eligibility, financial capacity, "
               "full technical compliance, procurement-law compliance, contractor qualifications or programme acceptability. All indicators below are prompts for professional review.")

def value(it):
    if it is None: return None
    if it.get("amount") is not None: return it["amount"]
    if it.get("quantity") is not None and it.get("rate") is not None: return it["quantity"] * it["rate"]
    return None

def _same_unit(a, b):
    return not a.get("norm_unit") or not b.get("norm_unit") or a["norm_unit"] == b["norm_unit"]

def completeness(imported, groups, n):
    names = [d["bidder"] for d in imported]
    missing, unpriced, desc_changes = [], [], []
    for g in groups:
        a = g["anchor"]; present = {bi for bi in g["items"]}
        if len(present) < n:
            for bi, d in enumerate(imported):
                if bi in present: continue
                priced_by = [imported[x]["bidder"] for x in present]
                missing.append({"bidder": d["bidder"], "item": a["effective_description"] or a["description"], "unit": a.get("unit", ""), "sheet": a["sheet"], "row": a["row"], "quantity_elsewhere": a.get("quantity"), "present_in": ", ".join(priced_by)})
        base = a.get("norm_effective", "")
        for bi, it in g["items"].items():
            if it is a: continue
            sim = SequenceMatcher(None, base, it.get("norm_effective", "")).ratio() if base and it.get("norm_effective") else 1.0
            ds_a = set(re.findall(r"\d+(?:[.,]\d+)?", base)); ds_b = set(re.findall(r"\d+(?:[.,]\d+)?", it.get("norm_effective", "")))
            if sim < 0.88 or (ds_a and ds_b and ds_a != ds_b):
                desc_changes.append({"bidder": imported[bi]["bidder"], "reference": a["effective_description"] or a["description"], "bidder_text": it["effective_description"] or it["description"], "sheet": it["sheet"], "row": it["row"],
                                     "reason": "Different numbers in the specification (sizes, grades, thickness)" if (ds_a and ds_b and ds_a != ds_b) else "Wording differs materially from the reference description"})
    for d in imported:
        for it in d["items"]:
            q, r, a = it.get("quantity"), it.get("rate"), it.get("amount")
            if q and q > 0 and not (r or a) and not it.get("is_allowance") and str(it.get("raw", {}).get("rate") or "").strip().lower() not in {"incl", "included", "inc", "nil"}:
                unpriced.append({"bidder": d["bidder"], "item": it["effective_description"] or it["description"], "unit": it.get("unit", ""), "quantity": q, "sheet": it["sheet"], "row": it["row"]})
    return missing, unpriced, desc_changes

def outliers(groups, imported, pct=35.0):
    out = []
    for gi, g in enumerate(groups, 1):
        a = g["anchor"]; pb = [(bi, it) for bi, it in g["items"].items() if it.get("rate") and it["rate"] > 0 and _same_unit(a, it)]
        if len(pb) < 3: continue
        med = median(it["rate"] for _, it in pb)
        for bi, it in pb:
            dev = (it["rate"] - med) / med * 100
            if dev >= pct or dev <= -pct:
                out.append({"bidder": imported[bi]["bidder"], "item": a["effective_description"] or a["description"], "unit": it.get("unit", ""), "sheet": it["sheet"], "row": it["row"], "rate": it["rate"], "median_rate": round(med, 2),
                            "deviation_pct": round(dev, 1), "direction": "Abnormally high" if dev > 0 else "Abnormally low", "quantity": it.get("quantity"), "bidders_compared": len(pb)})
    return sorted(out, key=lambda x: -abs(x["deviation_pct"]))

def unbalanced(groups, imported, early_fraction=0.30):
    """Front-loading / unbalanced indicators. Items are ordered as in the anchor BOQ; 'early' = first 30% by count."""
    res = []
    n = len(imported); ng = len(groups)
    if ng < 6 or n < 2: return res
    cut = int(ng * early_fraction)
    shares = {}
    for bi, d in enumerate(imported):
        early = sum((value(g["items"].get(bi)) or 0) for g in groups[:cut]); allv = sum((value(g["items"].get(bi)) or 0) for g in groups)
        shares[bi] = (early / allv) if allv else None
    for bi, d in enumerate(imported):
        others = [s for k, s in shares.items() if k != bi and s is not None]
        if shares[bi] is None or not others: continue
        om = sum(others) / len(others)
        if om > 0 and shares[bi] > om * 1.25 and shares[bi] - om >= 0.05:
            res.append({"bidder": d["bidder"], "indicator": "Possible front-loading", "severity": "Medium",
                        "detail": f"{shares[bi]*100:.1f}% of the matched value falls in the first {int(early_fraction*100)}% of items, against an average of {om*100:.1f}% for the other bidders.",
                        "action": "Compare early-stage rates (preliminaries, substructure) with the other bids and check the payment and advance terms."})
    # rate-level imbalance: early items above and later items below the group median
    if n >= 3:
        for bi, d in enumerate(imported):
            hi_early = lo_late = 0.0; cnt_hi = cnt_lo = 0
            for gi, g in enumerate(groups):
                it = g["items"].get(bi); a = g["anchor"]
                rates = [x["rate"] for x in g["items"].values() if x.get("rate") and x["rate"] > 0 and _same_unit(a, x)]
                if not it or not it.get("rate") or it["rate"] <= 0 or len(rates) < 3 or not it.get("quantity"): continue
                med = median(rates); diff = (it["rate"] - med) * it["quantity"]
                if gi < cut and it["rate"] >= med * 1.4: hi_early += diff; cnt_hi += 1
                if gi >= ng - cut and it["rate"] <= med * 0.6: lo_late += -diff; cnt_lo += 1
            total = sum((value(g["items"].get(bi)) or 0) for g in groups)
            if cnt_hi >= 2 and cnt_lo >= 2 and total and hi_early / total > 0.02:
                res.append({"bidder": d["bidder"], "indicator": "Unbalanced rates (high early, low late)", "severity": "Medium",
                            "detail": f"{cnt_hi} early items are priced 40%+ above the median of the bidders and {cnt_lo} late items 40%+ below it. The early overpricing is {hi_early/total*100:.1f}% of the bid.",
                            "action": "Investigate the pricing strategy; a rate-by-rate review and cash-flow check are recommended. This is not proof of misconduct."})
    return res

def commercial_review(imported, commercial):
    commercial = commercial or {}
    table, flags = [], []
    totals = {}
    for d in imported:
        items = d["items"]; tot = sum((value(i) or 0) for i in items)
        ps = sum((value(i) or 0) for i in items if i.get("is_allowance"))
        pre = sum((value(i) or 0) for i in items if re.search(r"preliminar|general items", (i.get("section", "") + " " + i["sheet"]).lower()))
        totals[d["bidder"]] = (tot, ps, pre)
    pre_share = {b: (v[2] / v[0]) for b, v in totals.items() if v[0]}
    med_pre = median(pre_share.values()) if pre_share else 0
    for d in imported:
        b = d["bidder"]; c = commercial.get(b, {}); tot, ps, pre = totals[b]
        row = {"bidder": b, "provisional_and_allowances": round(ps, 2), "preliminaries": round(pre, 2), "preliminaries_pct": round(pre / tot * 100, 2) if tot else None,
               "tax_included": c.get("tax_included"), "tax_rate_pct": c.get("tax_rate_pct"), "discount_pct": c.get("discount_pct"), "discount_amount": c.get("discount_amount"), "validity_days": c.get("validity_days"),
               "currency": c.get("currency"), "qualifications": c.get("qualifications", ""), "exclusions": c.get("exclusions", ""), "deviations": c.get("deviations", ""), "alternatives": c.get("alternatives", "")}
        table.append(row)
        for k, label in (("qualifications", "Qualification"), ("exclusions", "Exclusion"), ("deviations", "Deviation"), ("alternatives", "Alternative offer")):
            if str(c.get(k, "")).strip(): flags.append({"bidder": b, "area": label, "severity": "High" if k in ("qualifications", "exclusions", "deviations") else "Medium", "detail": str(c[k]).strip(), "source": "Entered by the evaluator"})
        if c.get("tax_included") is None: flags.append({"bidder": b, "area": "Tax treatment", "severity": "Medium", "detail": "Tax treatment (included/excluded) not recorded; totals may not be on a common basis.", "source": "Evaluator input missing"})
        if c.get("validity_days") in (None, ""): flags.append({"bidder": b, "area": "Bid validity", "severity": "Low", "detail": "Bid validity period not recorded.", "source": "Evaluator input missing"})
        if pre_share.get(b) is not None and med_pre and len(pre_share) >= 3 and abs(pre_share[b] - med_pre) / med_pre > 0.5:
            flags.append({"bidder": b, "area": "Preliminaries", "severity": "Medium", "detail": f"Preliminaries are {pre_share[b]*100:.1f}% of the bid against a median of {med_pre*100:.1f}%.", "source": "Calculated"})
        for rw in d.get("rows", []):
            if rw["kind"] in ("text", "parent", "section", "item") and COMMERCIAL_TERMS.search(rw.get("description", "")) and not rw.get("is_allowance") and rw["kind"] != "item":
                flags.append({"bidder": b, "area": "Text in the BOQ", "severity": "Medium", "detail": f"{rw['sheet']}, row {rw['row']}: {rw['description'][:200]}", "source": "Found in the bidder\u2019s BOQ; may be a qualification or condition"})
    return table, flags

def normalise(bidder_totals, imported, groups, commercial, options):
    opts = {"basis": "tax_exclusive", "apply_arithmetic_corrections": False, "add_omitted_items": False, "base_currency": None, "fx": {}}
    opts.update(options or {}); commercial = commercial or {}
    assumptions = ["Arithmetic corrections are NOT applied unless enabled, because the tender documents\u2019 own correction rules govern.",
                   "No exchange rate, tax or discount is assumed: each adjustment below uses only values entered by the evaluator."]
    out = []
    for bi, d in enumerate(imported):
        b = d["bidder"]; c = commercial.get(b, {}); tot = next(x["total"] for x in bidder_totals if x["bidder"] == b); adj = []; cur = tot
        if opts["apply_arithmetic_corrections"]:
            corr = 0.0
            for it in d["items"]:
                q, r, a = it.get("quantity"), it.get("rate"), it.get("amount")
                if q is not None and r is not None and a is not None and abs(a - q * r) > 0.05: corr += q * r - a
            if abs(corr) > 0.005: adj.append({"type": "Arithmetic correction (quantity \u00d7 rate)", "amount": round(corr, 2), "assumption": "Corrected to quantity \u00d7 rate; confirm this matches the tender rules."}); cur += corr
        if opts["add_omitted_items"]:
            add = 0.0
            for g in groups:
                if bi in g["items"]: continue
                others = [x for x in g["items"].values() if x.get("rate") and x.get("quantity")]
                if others: add += median(x["rate"] for x in others) * (g["anchor"].get("quantity") or 0)
            if add: adj.append({"type": "Estimated value of omitted items", "amount": round(add, 2), "assumption": "Priced at the median rate of the other bidders (screening estimate only)."}); cur += add
        dp, da = c.get("discount_pct"), c.get("discount_amount")
        if dp: adj.append({"type": f"Discount {dp}%", "amount": round(-cur * dp / 100, 2), "assumption": "Discount applied to the evaluated total as stated by the bidder."}); cur -= cur * dp / 100
        if da: adj.append({"type": "Discount amount", "amount": round(-float(da), 2), "assumption": "Fixed discount stated by the bidder."}); cur -= float(da)
        ti, tr = c.get("tax_included"), c.get("tax_rate_pct")
        if opts["basis"] == "tax_exclusive" and ti is True and tr:
            ex = cur / (1 + tr / 100); adj.append({"type": f"Remove tax ({tr}%)", "amount": round(ex - cur, 2), "assumption": "Bid stated to include tax; removed to compare on a tax-exclusive basis."}); cur = ex
        elif opts["basis"] == "tax_inclusive" and ti is False and tr:
            inc = cur * (1 + tr / 100); adj.append({"type": f"Add tax ({tr}%)", "amount": round(inc - cur, 2), "assumption": "Bid stated to exclude tax; added to compare on a tax-inclusive basis."}); cur = inc
        elif ti is None: assumptions.append(f"{b}: tax treatment not stated, so no tax adjustment was made.")
        ccy = c.get("currency")
        if ccy and opts["base_currency"] and ccy != opts["base_currency"]:
            fx = opts["fx"].get(ccy)
            if fx: adj.append({"type": f"Currency {ccy} \u2192 {opts['base_currency']} at {fx}", "amount": round(cur * fx - cur, 2), "assumption": "Exchange rate entered by the evaluator."}); cur *= fx
            else: assumptions.append(f"{b}: currency {ccy} differs from {opts['base_currency']} but no exchange rate was entered; total is not converted.")
        out.append({"bidder": b, "as_submitted": tot, "adjustments": adj, "normalised_total": round(cur, 2)})
    rank = sorted(out, key=lambda x: x["normalised_total"])
    for i, x in enumerate(rank, 1): x["rank_by_total"] = i
    return out, assumptions, opts

def reconcile(imported, groups, benchmark_idx):
    """Per bidder vs benchmark: total difference = rate effect + quantity effect + recorded-amount differences
    + items without quantity/rate + bidder-only items - benchmark-only items (+ rounding residual)."""
    rows = []
    for bi, d in enumerate(imported):
        if bi == benchmark_idx: continue
        tot_b = sum((value(i) or 0) for i in d["items"]); tot_0 = sum((value(i) or 0) for i in imported[benchmark_idx]["items"])
        rate_e = qty_e = rec_adj = other = b_only = o_only = 0.0
        in_groups = {bi: set(), benchmark_idx: set()}
        for g in groups:
            ib, i0 = g["items"].get(bi), g["items"].get(benchmark_idx)
            if ib is not None: in_groups[bi].add(id(ib))
            if i0 is not None: in_groups[benchmark_idx].add(id(i0))
            vb, v0 = value(ib), value(i0)
            if ib is not None and i0 is not None:
                if all(x is not None for x in (ib.get("quantity"), ib.get("rate"), i0.get("quantity"), i0.get("rate"))) and _same_unit(ib, i0):
                    q1, r1, q0, r0 = ib["quantity"], ib["rate"], i0["quantity"], i0["rate"]
                    rate_e += (r1 - r0) * (q1 + q0) / 2; qty_e += (q1 - q0) * (r1 + r0) / 2
                    rec_adj += ((vb or 0) - q1 * r1) - ((v0 or 0) - q0 * r0)
                else: other += (vb or 0) - (v0 or 0)
            elif ib is not None: b_only += vb or 0
            elif i0 is not None: o_only += v0 or 0
        for it in d["items"]:
            if id(it) not in in_groups[bi]: b_only += value(it) or 0
        for it in imported[benchmark_idx]["items"]:
            if id(it) not in in_groups[benchmark_idx]: o_only += value(it) or 0
        diff = tot_b - tot_0
        resid = diff - (rate_e + qty_e + rec_adj + other + b_only - o_only)
        rows.append({"bidder": d["bidder"], "benchmark": imported[benchmark_idx]["bidder"], "total_difference": round(diff, 2), "rate_effect": round(rate_e, 2), "quantity_effect": round(qty_e, 2),
                     "recorded_amount_differences": round(rec_adj, 2), "items_missing_quantity_or_rate": round(other, 2), "bidder_only_items": round(b_only, 2), "benchmark_only_items": round(-o_only, 2), "residual": round(resid, 2)})
    return rows

def risk_register(summary, missing, unpriced, desc_changes, outs, unbal, comm_flags, arithmetic, unit_mismatches, linked):
    reg = []
    def add(bidder, area, sev, issue, action): reg.append({"id": f"R{len(reg)+1:03d}", "bidder": bidder, "area": area, "severity": sev, "issue": issue, "action": action})
    for x in arithmetic: add(x["bidder"], "Arithmetic", "High", f"{x['sheet']} row {x['row']}: amount {x['recorded_amount']:,.2f} differs from quantity \u00d7 rate {x['calculated_amount']:,.2f}.", "Apply the tender\u2019s arithmetic-correction rule and notify the bidder if required.")
    by_b = {}
    for x in missing: by_b.setdefault(x["bidder"], []).append(x)
    for b, lst in by_b.items(): add(b, "Completeness", "High" if len(lst) >= 3 else "Medium", f"{len(lst)} item(s) found in other bids were not matched in this bid (e.g. {lst[0]['item'][:80]}).", "Check for omitted scope or renamed items before comparing totals.")
    by_b = {}
    for x in unpriced: by_b.setdefault(x["bidder"], []).append(x)
    for b, lst in by_b.items(): add(b, "Completeness", "High", f"{len(lst)} measured item(s) carry a quantity but no rate or amount.", "Seek clarification: unpriced items are a scope and award risk.")
    for x in desc_changes[:50]: add(x["bidder"], "Description", "Medium", f"{x['sheet']} row {x['row']}: {x['reason']}.", "Compare the bidder\u2019s wording with the original description and confirm scope.")
    for x in unit_mismatches: add("(several)", "Units", "Medium", f"Units differ for \u201c{x['item'][:70]}\u201d: {x['units_by_bidder']}.", "Confirm quantities are comparable before using rates.")
    for x in outs[:40]: add(x["bidder"], "Pricing", "Medium", f"{x['direction']} rate for \u201c{x['item'][:60]}\u201d: {x['rate']:,.2f} vs median {x['median_rate']:,.2f} ({x['deviation_pct']:+.0f}%).", "Request a rate build-up; check for misunderstanding or unbalanced pricing.")
    for x in unbal: add(x["bidder"], "Pricing", x["severity"], f"{x['indicator']}: {x['detail']}", x["action"])
    for x in comm_flags: add(x["bidder"], "Commercial", x["severity"], f"{x['area']}: {x['detail'][:220]}", "Assess against the tender conditions before award.")
    for x in linked:
        if x["flagged"]: add("(several)", "Quantities", "Low", f"Related quantities: {x['rule']} may not be consistent.", "Check against drawings and measurement rules.")
    order = {"High": 0, "Medium": 1, "Low": 2}
    reg.sort(key=lambda r: order[r["severity"]])
    for i, r in enumerate(reg, 1): r["id"] = f"R{i:03d}"
    return reg
