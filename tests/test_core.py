from pathlib import Path
from openpyxl import Workbook, load_workbook
from app.core.importer import import_boq
from app.core.audit import run_audit
from app.core.tender import evaluate_tenders

BASE=Path(__file__).resolve().parents[1]

def make_boq(path, rate_factor=1.0, qty_factor=1.0, bad_amount=False, include_link=True):
    wb=Workbook(); ws=wb.active; ws.title="Bill 01"
    ws.append(["Item No","Description","Unit","Quantity","Rate","Amount"])
    rows=[
        ["1.1","Excavate foundation trenches in ordinary soil","m3",100*qty_factor,2000*rate_factor,100*qty_factor*2000*rate_factor],
        ["1.2","Supply and place C25 concrete to foundations","m3",25*qty_factor,80000*rate_factor,25*qty_factor*80000*rate_factor],
        ["1.3","Supply and fix reinforcement steel bars grade 500","kg",1500,1800*rate_factor,1500*1800*rate_factor],
        ["1.4","Construct 150mm concrete block walling in cement mortar","m2",200*qty_factor,15000*rate_factor,200*qty_factor*15000*rate_factor],
        ["1.5","Supply and lay sand bedding to paving","m2",300*qty_factor,4000*rate_factor,300*qty_factor*4000*rate_factor],
        ["1.6","Supply and lay interlocking paving blocks","m2",(300*qty_factor if include_link else 240),25000*rate_factor,(300*qty_factor if include_link else 240)*25000*rate_factor],
    ]
    if bad_amount: rows[0][-1] += 5000
    for row in rows: ws.append(row)
    wb.save(path)

def test_import_and_arithmetic(tmp_path):
    p=tmp_path/"bad.xlsx"; make_boq(p,bad_amount=True)
    data=import_boq(p)
    assert data["item_count"]==6
    result=run_audit(p)
    assert any(f["category"]=="Miscalculation" for f in result["findings"])

def test_tender_comparison_and_cost_drivers(tmp_path):
    a=tmp_path/"a.xlsx"; b=tmp_path/"b.xlsx"; c=tmp_path/"c.xlsx"
    make_boq(a,rate_factor=1.0,qty_factor=1.0)
    make_boq(b,rate_factor=1.15,qty_factor=1.0)
    make_boq(c,rate_factor=1.05,qty_factor=1.08)
    result=evaluate_tenders([{"name":"Bidder A","path":str(a)},{"name":"Bidder B","path":str(b)},{"name":"Bidder C","path":str(c)}])
    assert result["summary"]["bidder_count"]==3
    assert result["summary"]["matched_groups"]==6
    assert result["cost_drivers"]
    assert result["summary"]["benchmark_bidder"]=="Bidder A"

def test_linked_quantity_flags(tmp_path):
    a=tmp_path/"a.xlsx"; b=tmp_path/"b.xlsx"
    make_boq(a,qty_factor=1.0)
    make_boq(b,qty_factor=1.0,include_link=False)
    result=evaluate_tenders([{"name":"A","path":str(a)},{"name":"B","path":str(b)}])
    rule=next(x for x in result["linked_quantities"] if x["rule"]=="Sand bedding/backing and paving")
    assert rule["flagged"]

def test_original_workbook_not_modified(tmp_path):
    p=tmp_path/"source.xlsx"; make_boq(p)
    before=p.read_bytes(); run_audit(p)
    assert p.read_bytes()==before

def test_reports_export(tmp_path):
    from app.core.reporting import export_audit_excel, export_tender_excel, export_tender_pdf
    p=tmp_path/"a.xlsx"; q=tmp_path/"b.xlsx"; make_boq(p); make_boq(q,rate_factor=1.1)
    audit=run_audit(p)
    aout=tmp_path/"audit_report.xlsx"; export_audit_excel(audit,aout)
    assert aout.exists() and aout.stat().st_size>1000
    tender=evaluate_tenders([{"name":"A","path":str(p)},{"name":"B","path":str(q)}])
    xout=tmp_path/"tender.xlsx"; pout=tmp_path/"tender.pdf"
    export_tender_excel(tender,xout); export_tender_pdf(tender,pout)
    assert xout.exists() and xout.stat().st_size>1000
    assert pout.exists() and pout.stat().st_size>1000

def test_vendor_package_one_engine_import_repaired(tmp_path):
    import sys
    sys.path.insert(0,str(BASE/"vendor"))
    from boq_auditor.engine import run_boq_audit
    p=tmp_path/"engine.xlsx"; make_boq(p)
    result=run_boq_audit(str(p))
    assert result["summary"]["items_audited"]>=1
    assert "findings" in result and "description_reviews" in result

def test_no_network_client_in_application_source():
    forbidden=("requests.","httpx.","urllib.request", "socket.create_connection", "http.client")
    for source in (BASE/"app").rglob("*.py"):
        if source.name=="licensing.py": continue      # the ONLY module allowed to talk to a server (licence/time verification)
        text=source.read_text(encoding="utf-8")
        assert not any(token in text for token in forbidden), f"Potential network client reference in {source}"

def test_four_bidder_comparison(tmp_path):
    files=[]
    for i,factor in enumerate([1.0,1.03,1.08,1.15],1):
        p=tmp_path/f"bid{i}.xlsx"; make_boq(p,rate_factor=factor); files.append({"name":f"Bidder {i}","path":str(p)})
    result=evaluate_tenders(files)
    assert result["summary"]["bidder_count"]==4
    assert len(result["bidders"])==4
    assert result["bidders"][0]["difference_vs_lowest"]==0

def test_formula_without_cached_result_is_flagged(tmp_path):
    p=tmp_path/"formula.xlsx"
    wb=Workbook(); ws=wb.active; ws.title="Bill 01"
    ws.append(["Item No","Description","Unit","Quantity","Rate","Amount"])
    ws.append(["1","Supply and place C25 concrete to foundations","m3",10,50000,"=D2*E2"])
    wb.save(p)
    result=import_boq(p)
    assert result["items"][0]["formula_uncached"]

def test_scanned_or_textless_pdf_warns(tmp_path):
    from reportlab.pdfgen import canvas
    from app.core.importer import import_boq
    p=tmp_path/"empty_scan.pdf"; c=canvas.Canvas(str(p)); c.showPage(); c.save()
    result=import_boq(p)
    assert result["item_count"]==0
    assert any("scanned PDF" in x for x in result["warnings"])

def test_combined_reference_checklists_preserve_both_sources():
    import json
    data=json.loads((BASE/"templates"/"combined_master_checklist.json").read_text(encoding="utf-8"))
    assert len(data)==726
    assert {x["source"] for x in data}=={"BOQ Auditor package 1","SpecValidator Pro package 2 master checklist"}

def test_unit_mismatch_is_flagged_and_excluded_from_rate_comparison(tmp_path):
    a=tmp_path/"a.xlsx"; b=tmp_path/"b.xlsx"
    make_boq(a); make_boq(b,rate_factor=1.2)
    wb=load_workbook(b); ws=wb["Bill 01"]; ws["C2"]="m2"; wb.save(b)
    result=evaluate_tenders([{"name":"A","path":str(a)},{"name":"B","path":str(b)}])
    assert result["summary"]["unit_mismatches"]>=1
    mismatch=next(x for x in result["comparisons"] if x["unit_mismatch"])
    assert mismatch["match_confidence"]=="Review"

def test_duplicate_bidder_names_rejected(tmp_path):
    a=tmp_path/"a.xlsx"; b=tmp_path/"b.xlsx"; make_boq(a); make_boq(b)
    import pytest
    with pytest.raises(ValueError,match="unique"):
        evaluate_tenders([{"name":"Same","path":str(a)},{"name":"same","path":str(b)}])
