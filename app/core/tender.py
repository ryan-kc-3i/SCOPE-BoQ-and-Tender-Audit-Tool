from __future__ import annotations
from pathlib import Path
from collections import defaultdict
from difflib import SequenceMatcher
from statistics import median
import json
from .importer import import_boq, norm
from . import tender_extras as X

ROOT=Path(__file__).resolve().parents[2]
RULES_PATH=ROOT/"templates"/"linked_quantity_rules.json"

def _similar(a,b):
    if not a or not b: return 0.0
    return SequenceMatcher(None,a,b).ratio()

def _match_score(a,b):
    unit_a=a.get("norm_unit",""); unit_b=b.get("norm_unit","")
    unit_score=1.0 if unit_a and unit_a==unit_b else (0.0 if unit_a and unit_b else 0.5)
    ea,eb=a.get("norm_effective",""),b.get("norm_effective","")
    desc=_similar(ea,eb) if ea and eb else _similar(a.get("norm_description",""),b.get("norm_description",""))
    no_a=norm(a.get("item_no","")); no_b=norm(b.get("item_no",""))
    code=1.0 if no_a and no_b and no_a==no_b else 0.0
    # Item number alone is never sufficient; description and unit remain relevant.
    score=0.62*desc + 0.23*unit_score + 0.15*code
    # Near-identical descriptions with different units are still the same item: match it so the unit mismatch is reported.
    if desc>=0.93 and unit_a and unit_b and unit_a!=unit_b: score=max(score,0.67)
    return score

def _line_value(item):
    q=item.get("quantity"); r=item.get("rate"); a=item.get("amount")
    if a is not None: return a
    if q is not None and r is not None: return q*r
    return None

def _find_candidate(anchor, candidates, used):
    scored=[]
    for idx,c in enumerate(candidates):
        if idx in used: continue
        score=_match_score(anchor,c)
        # Strong exact item number + same unit can help when descriptions vary modestly.
        if score>=0.66: scored.append((score,idx,c))
    scored.sort(reverse=True,key=lambda x:x[0])
    if not scored: return None,0.0,False
    ambiguous=len(scored)>1 and scored[0][0]-scored[1][0]<0.035
    return scored[0][2],scored[0][0],ambiguous,scored[0][1]

def _load_rules(path=None):
    p=Path(path) if path else RULES_PATH
    return json.loads(p.read_text(encoding="utf-8"))

def _find_rule_item(items, keywords, used_ids):
    hits=[]
    for i,it in enumerate(items):
        if i in used_ids: continue
        d=norm(it["description"])
        if any(norm(k) in d for k in keywords):
            # Prefer the best lexical match to the longest rule phrase.
            score=max((_similar(norm(k),d) for k in keywords),default=0)
            hits.append((score,i,it))
    return max(hits,default=(0,None,None),key=lambda x:x[0])

def evaluate_tenders(bidders, currency="RWF", match_threshold=0.66, rate_spread_pct=5.0, quantity_spread_pct=5.0, linked_rules_path=None, commercial=None, options=None, progress=None):
    """bidders: [{name, path}]. Uses symmetric rate/quantity variance decomposition."""
    if len(bidders)<2: raise ValueError("Tender evaluation needs at least two bidders.")
    if len(bidders)>10: raise ValueError("This release supports up to ten bidders in one comparison.")
    names=[str(b.get("name","")).strip().casefold() for b in bidders]
    if any(not n for n in names): raise ValueError("Every bidder must have a non-empty name.")
    if len(set(names))!=len(names): raise ValueError("Bidder names must be unique so comparison columns remain unambiguous.")
    imported=[]; prog=progress or (lambda m,p:None)
    for k,b in enumerate(bidders):
        prog(f"Reading {b['name']}'s BOQ",5+int(25*k/len(bidders)))
        data=import_boq(b["path"]); data["bidder"]=b["name"]; imported.append(data)
        if not data["items"]: raise ValueError(f"No items extracted from {b['name']}'s file. Check the import log before evaluation.")
    # Anchor on the bidder with the largest number of extracted rows to reduce orphan matches.
    prog("Matching corresponding items across bids",35)
    anchor_idx=max(range(len(imported)),key=lambda i:len(imported[i]["items"]))
    anchor=imported[anchor_idx]; groups=[]; used={i:set() for i in range(len(imported))}
    for ai,aitem in enumerate(anchor["items"]):
        group={anchor_idx:aitem}; used[anchor_idx].add(ai); match_meta=[]
        for bi,data in enumerate(imported):
            if bi==anchor_idx: continue
            candidates=data["items"]; best=_find_candidate(aitem,candidates,used[bi])
            if best[0] is not None:
                item,score,ambiguous,cidx=best
                if score>=match_threshold:
                    group[bi]=item; used[bi].add(cidx)
                    match_meta.append({"bidder":data["bidder"],"score":score,"ambiguous":ambiguous})
        groups.append({"anchor":aitem,"items":group,"match_meta":match_meta})
    # Matched item comparison table and per-bidder totals.
    bidder_totals=[]; total_by_bidder={}; missing_amount=[]
    for data in imported:
        total=0.0; known=0
        for it in data["items"]:
            v=_line_value(it)
            if v is not None: total+=v; known+=1
        total_by_bidder[data["bidder"]]=round(total,2)
        bidder_totals.append({"bidder":data["bidder"],"total":round(total,2),"items":len(data["items"]),"priced_items":known,"warnings":data["warnings"]})
    benchmark=min(bidder_totals,key=lambda x:x["total"])["bidder"]
    benchmark_index=next(i for i,x in enumerate(imported) if x["bidder"]==benchmark)
    benchmark_data=imported[benchmark_index]
    for b in bidder_totals:
        b["difference_vs_lowest"] = round(b["total"] - total_by_bidder[benchmark], 2)
        b["difference_pct_vs_lowest"] = round((b["difference_vs_lowest"] / total_by_bidder[benchmark] * 100), 2) if total_by_bidder[benchmark] else None
    # Align item row cost drivers using benchmark as base; groups are anchored to most complete bid.
    comparisons=[]; cost_drivers=[]; arithmetic=[]; rate_variations=[]; quantity_variations=[]; unit_mismatches=[]
    for gi,g in enumerate(groups,1):
        anchor_item=g["anchor"]; per_bid={}
        for bi,data in enumerate(imported):
            it=g["items"].get(bi)
            if it is not None: per_bid[data["bidder"]]=it
        vals=[]
        for name,it in per_bid.items():
            q=it.get("quantity"); r=it.get("rate"); a=it.get("amount")
            if q is not None and r is not None and a is not None:
                calc=q*r; diff=a-calc
                if abs(diff)>0.05: arithmetic.append({"bidder":name,"sheet":it["sheet"],"row":it["row"],"item_no":it["item_no"],"description":it["description"],"qty":q,"rate":r,"recorded_amount":a,"calculated_amount":round(calc,2),"difference":round(diff,2)})
            vals.append((name,it))
        anchor_unit=anchor_item.get("norm_unit","")
        mismatched_units={name:it.get("unit","") for name,it in per_bid.items() if anchor_unit and it.get("norm_unit","") and it.get("norm_unit")!=anchor_unit}
        if mismatched_units:
            unit_mismatches.append({"item":anchor_item["description"],"anchor_unit":anchor_item.get("unit",""),"units_by_bidder":{name:it.get("unit","") for name,it in per_bid.items()},"anchor_bidder":anchor["bidder"]})
        comparable_vals=[(name,it) for name,it in vals if not anchor_unit or not it.get("norm_unit") or it.get("norm_unit")==anchor_unit]
        rates=[it["rate"] for _,it in comparable_vals if it.get("rate") is not None and it["rate"]>0]
        qtys=[it["quantity"] for _,it in comparable_vals if it.get("quantity") is not None]
        rate_spread=(max(rates)-min(rates))/median(rates)*100 if len(rates)>=2 and median(rates)>0 else 0
        qty_spread=(max(qtys)-min(qtys))/median(qtys)*100 if len(qtys)>=2 and median(qtys)>0 else 0
        row={"group_id":f"T{gi:04d}","anchor_sheet":anchor_item["sheet"],"anchor_row":anchor_item["row"],"item_no":anchor_item["item_no"],"description":anchor_item["description"],"unit":anchor_item["unit"],"rate_spread_pct":round(rate_spread,2),"quantity_spread_pct":round(qty_spread,2),"matched_bidders":len(per_bid),"total_bidders":len(imported),"match_confidence":"Review" if (any(m["ambiguous"] for m in g["match_meta"]) or mismatched_units) else ("Matched" if len(per_bid)==len(imported) else "Partial match"),"unit_mismatch":bool(mismatched_units),"units_by_bidder":{name:it.get("unit","") for name,it in per_bid.items()}}
        for data in imported:
            it=per_bid.get(data["bidder"])
            row[data["bidder"]+" Qty"]=it.get("quantity") if it else None
            row[data["bidder"]+" Rate"]=it.get("rate") if it else None
            row[data["bidder"]+" Amount"]=round(_line_value(it),2) if it and _line_value(it) is not None else None
        comparisons.append(row)
        if rate_spread>=rate_spread_pct and len(rates)>=2:
            rate_variations.append({"item":anchor_item["description"],"unit":anchor_item["unit"],"spread_pct":round(rate_spread,2),"rates":{n:it.get("rate") for n,it in per_bid.items()},"quantities":{n:it.get("quantity") for n,it in per_bid.items()},"sheets":{n:it.get("sheet") for n,it in per_bid.items()}})
        if qty_spread>=quantity_spread_pct and len(qtys)>=2:
            quantity_variations.append({"item":anchor_item["description"],"unit":anchor_item["unit"],"spread_pct":round(qty_spread,2),"quantities":{n:it.get("quantity") for n,it in per_bid.items()}})
        # Decompose total line value delta into rate and quantity components.
        base=per_bid.get(benchmark)
        if base and base.get("quantity") is not None and base.get("rate") is not None:
            q0=float(base["quantity"]); r0=float(base["rate"])
            for name,it in per_bid.items():
                if name==benchmark or it.get("quantity") is None or it.get("rate") is None: continue
                if base.get("norm_unit") and it.get("norm_unit") and base.get("norm_unit")!=it.get("norm_unit"): continue
                q=float(it["quantity"]); r=float(it["rate"])
                rate_effect=(r-r0)*(q+q0)/2
                qty_effect=(q-q0)*(r+r0)/2
                delta=rate_effect+qty_effect
                if abs(delta)>0.01:
                    cost_drivers.append({"bidder":name,"benchmark":benchmark,"item":anchor_item["description"],"sheet":it["sheet"],"row":it["row"],"unit":it["unit"],"benchmark_qty":q0,"bidder_qty":q,"benchmark_rate":r0,"bidder_rate":r,"rate_effect":round(rate_effect,2),"quantity_effect":round(qty_effect,2),"total_difference":round(delta,2),"absolute_difference":abs(delta)})
    # Unmatched bidder items are surfaced separately and not silently treated as zero priced scope.
    unmatched=[]
    for bi,data in enumerate(imported):
        for ii,it in enumerate(data["items"]):
            if ii not in used[bi]: unmatched.append({"bidder":data["bidder"],"sheet":it["sheet"],"row":it["row"],"item_no":it["item_no"],"description":it["description"],"unit":it["unit"],"quantity":it["quantity"],"rate":it["rate"],"amount":it["amount"]})
    # Built-in and user-editable linked-quantity rules. Only detected candidate pairs are compared.
    rules=_load_rules(linked_rules_path); linked=[]
    for rule in rules:
        per_bid={}
        for data in imported:
            used_local=set(); a=_find_rule_item(data["items"],rule["a"],used_local); 
            if a[1] is not None: used_local.add(a[1])
            b=_find_rule_item(data["items"],rule["b"],used_local)
            if a[2] is not None and b[2] is not None:
                qa=a[2].get("quantity"); qb=b[2].get("quantity")
                if qa is not None and qb is not None and max(abs(qa),abs(qb))>0:
                    ratio=qa/qb if qb else None
                    gap=abs(qa-qb)/max(abs(qa),abs(qb))*100
                    per_bid[data["bidder"]]={"item_a":a[2]["description"],"item_b":b[2]["description"],"qty_a":qa,"qty_b":qb,"ratio":round(ratio,4) if ratio is not None else None,"gap_pct":round(gap,2),"sheet_a":a[2]["sheet"],"row_a":a[2]["row"],"sheet_b":b[2]["sheet"],"row_b":b[2]["row"]}
        if per_bid:
            gaps=[x["gap_pct"] for x in per_bid.values()]
            gap_spread=max(gaps)-min(gaps) if len(gaps)>1 else 0
            tol=float(rule.get("tolerance_pct",5))
            # Flag both a same-bid internal mismatch and cross-bid relationship inconsistency.
            flagged=any(x["gap_pct"]>tol for x in per_bid.values()) or gap_spread>tol
            linked.append({"rule":rule["name"],"relationship":rule.get("relationship","related_quantity"),"tolerance_pct":tol,"note":rule.get("note",""),"flagged":flagged,"bidders":per_bid,"gap_spread_pct":round(gap_spread,2)})
    # Rank cost drivers by absolute contribution. Keep positive/negative direction visible.
    cost_drivers.sort(key=lambda x:x["absolute_difference"],reverse=True)
    # Add item rate/quantity spread summaries and match coverage.
    prog("Analysing completeness, pricing and commercial terms",70)
    missing,unpriced,desc_changes=X.completeness(imported,groups,len(imported))
    outs=X.outliers(groups,imported); unbal=X.unbalanced(groups,imported)
    comm_table,comm_flags=X.commercial_review(imported,commercial)
    normalised,assumptions,opts=X.normalise(bidder_totals,imported,groups,commercial,options)
    recon=X.reconcile(imported,groups,benchmark_index)
    summary={"bidder_count":len(imported),"matched_groups":len(comparisons),"rate_variations":len(rate_variations),"quantity_variations":len(quantity_variations),"unit_mismatches":len(unit_mismatches),"linked_quantity_flags":sum(x["flagged"] for x in linked),"arithmetic_discrepancies":len(arithmetic),"unmatched_items":len(unmatched),"benchmark_bidder":benchmark,"currency":currency}
    register=X.risk_register(summary,missing,unpriced,desc_changes,outs,unbal,comm_flags,arithmetic,unit_mismatches,linked)
    summary.update({"missing_items":len(missing),"unpriced_items":len(unpriced),"description_changes":len(desc_changes),"rate_outliers":len(outs),"unbalanced_indicators":len(unbal),"commercial_flags":len(comm_flags),"risks_high":sum(r["severity"]=="High" for r in register),"risks_medium":sum(r["severity"]=="Medium" for r in register),"risks_low":sum(r["severity"]=="Low" for r in register)})
    prog("Evaluation complete",100)
    return {"missing_items":missing,"unpriced_items":unpriced,"description_changes":desc_changes,"rate_outliers":outs,"unbalanced":unbal,"commercial_table":comm_table,"commercial_flags":comm_flags,"normalised":normalised,"normalisation_assumptions":assumptions,"normalisation_options":opts,"reconciliation":recon,"risk_register":register,"limitations":X.LIMITATIONS,"summary":summary,"bidders":bidder_totals,"comparisons":comparisons,"cost_drivers":cost_drivers,"rate_variations":rate_variations,"quantity_variations":quantity_variations,"unit_mismatches":unit_mismatches,"linked_quantities":linked,"arithmetic":arithmetic,"unmatched":unmatched,"import_logs":[{"bidder":d["bidder"],"file":d["file_name"],"items":d["item_count"],"warnings":d["warnings"],"sheets":d["logs"]} for d in imported],"currency":currency}
