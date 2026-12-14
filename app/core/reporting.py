from __future__ import annotations
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm

NAVY="111111"; BLUE="2F75B5"; PALE="EAF1F8"; LIGHT="F5F7FA"
def _write_sheet(wb,name,headers,rows):
    ws=wb.create_sheet(name[:31]); ws.append(headers)
    for row in rows: ws.append([_safe(v) for v in row])
    for c in ws[1]: c.font=Font(bold=True,color="FFFFFF"); c.fill=PatternFill("solid",fgColor=NAVY); c.alignment=Alignment(wrap_text=True,vertical="center")
    ws.freeze_panes="A2"; ws.auto_filter.ref=ws.dimensions
    for col in ws.columns:
        letter=get_column_letter(col[0].column)
        vals=[len(str(c.value or "")) for c in col[:150]]
        ws.column_dimensions[letter].width=min(48,max(12,max(vals,default=12)+2))
        for c in col[1:]: c.alignment=Alignment(vertical="top",wrap_text=True)
    return ws

def _safe(v):
    if isinstance(v,(dict,list,tuple)): return str(v)
    if isinstance(v,float): return round(v,2)
    return v

AUDIT_COLS=["ID","Severity","Category","Workbook","Worksheet","Row","Item no","Item description","Related item (sheet / row / description)","What needs attention","Why it was flagged","What to check","Measurement-rule reference","Hidden sheet"]
def _frow(f):
    rel=f.get("related"); r=f"{rel['sheet']} / row {rel['row']} / {rel['description']}" if rel else ""
    return [f["id"],f["severity"],f["category"],f["workbook"],f["sheet"],f["row"],f["item_no"],f["description"],r,f["title"],f["why"],f["check"],f.get("reference",""),"Yes" if f.get("hidden_sheet") else ""]

def export_audit_excel(result,path):
    from ..version import APP_NAME,FULL_NAME,VERSION
    wb=Workbook(); ws=wb.active; ws.title="Summary"; s=result["summary"]
    ws.append([f"{APP_NAME} \u2014 BOQ AUDIT"]); ws.append([FULL_NAME+f"  \u00b7  Version {VERSION}"]); ws.append([])
    for k,v in [("Source file",s["file"]),("Measured items read",s["items"]),("Findings",s["findings"]),("High",s["high"]),("Medium",s["medium"]),("Low",s["low"])]: ws.append([k,v])
    ws.append([])
    for c,n in s["by_category"].items(): ws.append([c,n])
    if result.get("hidden_sheets"):
        ws.append([]); ws.append(["Hidden worksheets"])
        for h in result["hidden_sheets"]: ws.append([h["sheet"],"included in audit" if h["included"] else "not audited",f"{h['findings']} finding(s)"])
    ws["A1"].font=Font(bold=True,size=16,color="FFFFFF"); ws["A1"].fill=PatternFill("solid",fgColor="111111"); ws["B1"].fill=PatternFill("solid",fgColor="111111")
    ws.column_dimensions["A"].width=38; ws.column_dimensions["B"].width=60
    fs=result["findings"]
    _write_sheet(wb,"All findings",AUDIT_COLS,[_frow(f) for f in fs])
    for cat in ["Miscalculation","Rate Discrepancy","Description Discrepancy","Missing Items","Review Warnings"]:
        _write_sheet(wb,cat,AUDIT_COLS,[_frow(f) for f in fs if f["category"]==cat])
    _write_sheet(wb,"Import Log",["Sheet","Status","Items","Hidden","Note"],[[x.get("sheet"),x.get("status"),x.get("items"),"Yes" if x.get("hidden") else "",x.get("note")] for x in result["import"]["logs"]])
    if result.get("drawings"):
        _write_sheet(wb,"Drawings read",["File","Type","Building","Level","Reference","Labels found","Problem"],[[d["file"],d["drawing_type"],d["building"],d["level"],d["reference"],", ".join(d["elements"]),d["problem"]] for d in result["drawings"]])
    for sh in wb.worksheets[1:]:
        for col in ("J","K","L","M"):
            if sh.title in [x.title for x in wb.worksheets]: sh.column_dimensions[col].width=60
    wb.save(path)

def export_audit_pdf(result,path):
    from ..version import APP_NAME,FULL_NAME,VERSION
    styles=getSampleStyleSheet(); sm=ParagraphStyle(name="sm",parent=styles["BodyText"],fontSize=8,leading=10)
    doc=SimpleDocTemplate(str(path),pagesize=landscape(A4),rightMargin=12*mm,leftMargin=12*mm,topMargin=12*mm,bottomMargin=12*mm)
    s=result["summary"]; story=[]
    icon=Path(__file__).resolve().parents[2]/"assets"/"scope_emblem_128.png"
    if icon.exists():
        from reportlab.platypus import Image
        story.append(Image(str(icon),width=16*mm,height=16*mm,hAlign="LEFT"))
    story+= [Paragraph(f"{APP_NAME} \u2014 BOQ Audit Report",styles["Title"]),Paragraph(f"{FULL_NAME} \u00b7 Version {VERSION}",styles["BodyText"]),Paragraph(f"File: {s['file']} \u00b7 Findings: {s['findings']} (High {s['high']}, Medium {s['medium']}, Low {s['low']})",styles["BodyText"]),Spacer(1,4*mm)]
    for cat in ["Miscalculation","Rate Discrepancy","Description Discrepancy","Missing Items","Review Warnings"]:
        fs=[f for f in result["findings"] if f["category"]==cat]
        if not fs: continue
        story.append(Paragraph(f"{cat} ({len(fs)})",styles["Heading2"]))
        data=[["Sev.","Location","What needs attention","Why / what to check"]]
        for f in fs:
            loc=f"{f['sheet']}" + (f", row {f['row']}" if f["row"]!="" else "")
            if f.get("related"): loc+=f"\nRelated: {f['related']['sheet']}, row {f['related']['row']}"
            data.append([f["severity"],Paragraph(loc.replace("\n","<br/>"),sm),Paragraph(f"<b>{f['title']}</b><br/>{f['description'][:160]}",sm),Paragraph(f"{f['why']}<br/><i>Check:</i> {f['check']}"+(f"<br/><i>Reference:</i> {f['reference']}" if f.get("reference") else ""),sm)])
        t=Table(data,colWidths=[16*mm,45*mm,70*mm,136*mm],repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#111111")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.3,colors.grey),("VALIGN",(0,0),(-1,-1),"TOP"),("FONTSIZE",(0,0),(-1,-1),8),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#F5F5F5")])]))
        story+= [t,Spacer(1,4*mm)]
    if not result["findings"]: story.append(Paragraph("No findings were raised.",styles["BodyText"]))
    doc.build(story)

def export_tender_excel(r,path):
    wb=Workbook(); ws=wb.active; ws.title="Executive Summary"
    ws.append(["SCOPE — TENDER EVALUATION"])
    for k,v in r["summary"].items(): ws.append([k.replace("_"," ").title(),v])
    ws.append([]); ws.append(["Bidder","Evaluated BOQ total","Difference vs lowest","Difference %","Extracted items","Priced items"])
    for b in r["bidders"]: ws.append([b["bidder"],b["total"],b["difference_vs_lowest"],b["difference_pct_vs_lowest"],b["items"],b["priced_items"]])
    ws.column_dimensions["A"].width=42; ws.column_dimensions["B"].width=26
    headers=["Group","Sheet","Row","Item No","Anchor description","Unit","Matched bidders","Match status","Unit mismatch","Units by bidder","Rate spread %","Quantity spread %"]
    for b in r["bidders"]:
        headers += [f"{b['bidder']} Qty",f"{b['bidder']} Rate",f"{b['bidder']} Amount"]
    rows=[]
    for x in r["comparisons"]:
        rows.append([x["group_id"],x["anchor_sheet"],x["anchor_row"],x["item_no"],x["description"],x["unit"],f"{x['matched_bidders']}/{x['total_bidders']}",x["match_confidence"],x["unit_mismatch"],x["units_by_bidder"],x["rate_spread_pct"],x["quantity_spread_pct"]]+[x.get(f"{b['bidder']} {suffix}") for b in r["bidders"] for suffix in ["Qty","Rate","Amount"]])
    _write_sheet(wb,"Bid Comparison",headers,rows)
    _write_sheet(wb,"Cost Drivers",["Bidder","Benchmark (lowest total)","Item","Sheet","Row","Unit","Benchmark Qty","Bidder Qty","Benchmark Rate","Bidder Rate","Rate effect","Quantity effect","Total difference"],[[x[k] for k in ["bidder","benchmark","item","sheet","row","unit","benchmark_qty","bidder_qty","benchmark_rate","bidder_rate","rate_effect","quantity_effect","total_difference"]] for x in r["cost_drivers"]])
    _write_sheet(wb,"Unit Mismatches",["Item","Anchor unit","Anchor bidder","Units by bidder"],[[x["item"],x["anchor_unit"],x["anchor_bidder"],x["units_by_bidder"]] for x in r["unit_mismatches"]])
    _write_sheet(wb,"Rate Variations",["Item","Unit","Rate spread %","Rates by bidder","Quantities by bidder"],[[x["item"],x["unit"],x["spread_pct"],x["rates"],x["quantities"]] for x in r["rate_variations"]])
    _write_sheet(wb,"Quantity Variations",["Item","Unit","Quantity spread %","Quantities by bidder"],[[x["item"],x["unit"],x["spread_pct"],x["quantities"]] for x in r["quantity_variations"]])
    linked=[]
    for rule in r["linked_quantities"]:
        for bidder,v in rule["bidders"].items(): linked.append([rule["rule"],bidder,rule["relationship"],rule["tolerance_pct"],v["item_a"],v["qty_a"],v["item_b"],v["qty_b"],v["gap_pct"],rule["flagged"],rule["note"]])
    _write_sheet(wb,"Linked Quantities",["Rule","Bidder","Expected relationship","Tolerance %","Item A","Qty A","Item B","Qty B","Gap %","Flagged for review","Interpretation"],linked)
    _write_sheet(wb,"Arithmetic Checks",["Bidder","Sheet","Row","Item No","Description","Qty","Rate","Recorded amount","Calculated amount","Difference"],[[x[k] for k in ["bidder","sheet","row","item_no","description","qty","rate","recorded_amount","calculated_amount","difference"]] for x in r["arithmetic"]])
    _write_sheet(wb,"Unmatched Items",["Bidder","Sheet","Row","Item No","Description","Unit","Quantity","Rate","Amount"],[[x[k] for k in ["bidder","sheet","row","item_no","description","unit","quantity","rate","amount"]] for x in r["unmatched"]])
    logs=[]
    for x in r["import_logs"]:
        for s in x["sheets"]: logs.append([x["bidder"],x["file"],x["items"],s.get("sheet"),s.get("status"),s.get("items"),s.get("note"),"; ".join(x["warnings"])])
    _write_sheet(wb,"Import Log",["Bidder","File","Total extracted","Sheet","Status","Sheet items","Import note","Warnings"],logs)
    _write_sheet(wb,"Methodology",["Topic","Explanation"],[
        ["Matching","Items are matched using description similarity, unit and item number. Possible ambiguous matches are marked Review; unmatched lines are listed separately."],
        ["Totals","Bid totals are calculated from line amounts where present, otherwise quantity × rate. This is a comparison total, not a certified tender sum."],
        ["Cost drivers","Rate and quantity effects use a symmetric decomposition: rate effect=(bid rate−benchmark rate)×average quantity; quantity effect=(bid quantity−benchmark quantity)×average rate. Their sum equals the matched line value difference based on quantity × rate. Bid totals may not reconcile exactly where recorded amounts are wrong, items are unmatched, or quantities/rates are missing."],
        ["Benchmark","The lowest calculated BOQ total is used as the comparison benchmark only. This does not mean that bidder should be awarded the contract."],
        ["Linked quantities","Default links are review heuristics. They must be confirmed against project measurement rules, drawings and specifications. A flag is not proof of an error."],
        ["PDF","PDF import is heuristic text extraction. Scanned PDFs/OCR and complex table reconstruction are not supported."],
        ["Exclusions","This tool does not evaluate eligibility, qualifications, taxes, discounts, arithmetic correction rules in procurement documents, deviations, exclusions, programme, technical compliance or contractual risk unless separately assessed."]
    ])
    _write_sheet(wb,"Risk Register",["ID","Bidder","Area","Severity","Issue","Recommended action"],[[x["id"],x["bidder"],x["area"],x["severity"],x["issue"],x["action"]] for x in r.get("risk_register",[])])
    _write_sheet(wb,"Missing Items",["Bidder","Item","Unit","Anchor sheet","Anchor row","Present in"],[[x["bidder"],x["item"],x["unit"],x["sheet"],x["row"],x["present_in"]] for x in r.get("missing_items",[])])
    _write_sheet(wb,"Unpriced Items",["Bidder","Item","Unit","Quantity","Sheet","Row"],[[x["bidder"],x["item"],x["unit"],x["quantity"],x["sheet"],x["row"]] for x in r.get("unpriced_items",[])])
    _write_sheet(wb,"Description Changes",["Bidder","Reference description","Bidder description","Sheet","Row","Reason"],[[x["bidder"],x["reference"],x["bidder_text"],x["sheet"],x["row"],x["reason"]] for x in r.get("description_changes",[])])
    _write_sheet(wb,"Rate Outliers",["Bidder","Item","Unit","Sheet","Row","Rate","Median rate","Deviation %","Direction"],[[x["bidder"],x["item"],x["unit"],x["sheet"],x["row"],x["rate"],x["median_rate"],x["deviation_pct"],x["direction"]] for x in r.get("rate_outliers",[])])
    _write_sheet(wb,"Unbalanced Pricing",["Bidder","Indicator","Severity","Detail","Suggested action"],[[x["bidder"],x["indicator"],x["severity"],x["detail"],x["action"]] for x in r.get("unbalanced",[])])
    _write_sheet(wb,"Commercial Review",["Bidder","Area","Severity","Detail","Source"],[[x["bidder"],x["area"],x["severity"],x["detail"],x["source"]] for x in r.get("commercial_flags",[])])
    _write_sheet(wb,"Normalised Bids",["Bidder","As submitted","Adjustment","Amount","Assumption","Normalised total","Rank"],[[n["bidder"],n["as_submitted"],a["type"],a["amount"],a["assumption"],n["normalised_total"],n["rank_by_total"]] for n in r.get("normalised",[]) for a in (n["adjustments"] or [{"type":"(none)","amount":0,"assumption":""}])]+[[ "Assumptions","","","",t,"",""] for t in r.get("normalisation_assumptions",[])])
    _write_sheet(wb,"Cost-driver Reconciliation",["Bidder","Benchmark","Total difference","Rate effect","Quantity effect","Recorded-amount differences","Items missing qty/rate","Bidder-only items","Benchmark-only items","Residual"],[[x["bidder"],x["benchmark"],x["total_difference"],x["rate_effect"],x["quantity_effect"],x["recorded_amount_differences"],x["items_missing_quantity_or_rate"],x["bidder_only_items"],x["benchmark_only_items"],x["residual"]] for x in r.get("reconciliation",[])])
    _write_sheet(wb,"Limitations",["Statement"],[[r.get("limitations","")]])
    wb.save(path)

def export_tender_pdf(r,path):
    styles=getSampleStyleSheet(); styles.add(ParagraphStyle(name="Small",parent=styles["BodyText"],fontSize=8,leading=10))
    doc=SimpleDocTemplate(str(path),pagesize=landscape(A4),rightMargin=12*mm,leftMargin=12*mm,topMargin=12*mm,bottomMargin=12*mm)
    story=[Paragraph("SCOPE — Tender Evaluation",styles["Title"]),Spacer(1,5*mm),Paragraph(f"Benchmark for comparison: <b>{r['summary']['benchmark_bidder']}</b> (lowest calculated BOQ total only; not an award recommendation).",styles["BodyText"]),Spacer(1,4*mm)]
    data=[["Bidder","Calculated BOQ total","Difference vs lowest","Difference %","Extracted items","Priced items"]]+[[b["bidder"],f"{b['total']:,.2f}",f"{b['difference_vs_lowest']:,.2f}",f"{b['difference_pct_vs_lowest'] or 0:.2f}%",b["items"],b["priced_items"]] for b in r["bidders"]]
    t=Table(data,repeatRows=1); t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#17365D")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.3,colors.grey),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#F2F5F9")]),("PADDING",(0,0),(-1,-1),5)])); story += [t,Spacer(1,5*mm)]
    story.append(Paragraph("Key review indicators",styles["Heading2"]))
    for k,v in r["summary"].items(): story.append(Paragraph(f"• {k.replace('_',' ').title()}: {v}",styles["BodyText"]))
    story += [Spacer(1,4*mm),Paragraph("Largest cost drivers (relative to the lowest calculated total bidder)",styles["Heading2"])]
    dd=[["Bidder","Item","Rate effect","Quantity effect","Total difference"]]
    for x in r["cost_drivers"][:15]: dd.append([x["bidder"],Paragraph(x["item"][:90],styles["Small"]),f"{x['rate_effect']:,.2f}",f"{x['quantity_effect']:,.2f}",f"{x['total_difference']:,.2f}"])
    if len(dd)==1: dd.append(["—","No matched cost drivers were available.","—","—","—"])
    t=Table(dd,colWidths=[30*mm,100*mm,35*mm,35*mm,40*mm],repeatRows=1); t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#17365D")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.3,colors.grey),("VALIGN",(0,0),(-1,-1),"TOP"),("PADDING",(0,0),(-1,-1),4)])); story.append(t)
    if r.get("risk_register"):
        story += [PageBreak(),Paragraph("Risk register",styles["Heading2"])]
        rr=[["ID","Bidder","Area","Sev.","Issue","Action"]]+[[x["id"],x["bidder"],x["area"],x["severity"],Paragraph(x["issue"][:260],styles["Small"]),Paragraph(x["action"],styles["Small"])] for x in r["risk_register"][:60]]
        t=Table(rr,colWidths=[14*mm,28*mm,26*mm,16*mm,110*mm,60*mm],repeatRows=1); t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#111111")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.3,colors.grey),("VALIGN",(0,0),(-1,-1),"TOP"),("FONTSIZE",(0,0),(-1,-1),8)])); story.append(t)
    story += [PageBreak(),Paragraph("Interpretation and limitations",styles["Heading2"]),Paragraph("Automated matching and linked-quantity checks are screening aids. Confirm ambiguous matches and quantity relationships against the tender documents, drawings, preambles and measurement rules. The lowest calculated total is not a recommendation to award. This report does not assess bidder eligibility, technical compliance, exclusions, taxes, discounts, qualifications or procurement-specific correction rules.",styles["BodyText"])]
    doc.build(story)
