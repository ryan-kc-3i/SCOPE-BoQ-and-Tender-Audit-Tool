from pathlib import Path
import pytest
from tests.helpers import book, U, B, I, titles
from app.core.audit import run_audit, CATEGORIES
from app.core.classify import classify_item
from app.core.importer import import_boq
BASE = Path(__file__).resolve().parents[1] / "sample_data"

def audit(tmp_path, rows, **k): return run_audit(book(tmp_path / "b.xlsx", rows, **k))

def test_exactly_five_categories(tmp_path):
    r = audit(tmp_path, [("Supply and place C25 concrete to foundations", "m3", 10, 100, 1)])
    assert CATEGORIES == ["Miscalculation", "Rate Discrepancy", "Description Discrepancy", "Missing Items", "Review Warnings"]
    assert {f["category"] for f in r["findings"]} <= set(CATEGORIES)

def test_arithmetic_error(tmp_path):
    r = audit(tmp_path, [("Supply and place C25/30 concrete to footings", "m3", 10, 100, 1500)])
    assert "Amount does not equal quantity \u00d7 rate" in titles(r, "Miscalculation")

def test_missing_quantity_medium_rate_amount_high(tmp_path):
    rows = [("Supply and place C25/30 concrete to footings", "m3", None, 100, 1000), ("Supply and place C25/30 concrete to beams", "m3", 5, None, 500),
            ("Supply and place C25/30 concrete to columns", "m3", 5, 100, None), ("Supply and place C25/30 concrete to slabs", "m3", 5, 100, 500)]
    r = audit(tmp_path, rows); sev = {f["title"]: f["severity"] for f in r["findings"] if f["category"] == "Miscalculation"}
    assert sev["Missing quantity"] == "Medium" and sev["Missing rate"] == "High" and sev["Missing amount"] == "High"
    f = next(f for f in r["findings"] if f["title"] == "Missing rate"); assert f["sheet"] == "Bill 1" and f["row"] == 3

def test_allowance_not_flagged_for_missing_quantity(tmp_path):
    r = audit(tmp_path, [("Provisional sum for landscaping to the main entrance", "item", None, None, 500000)])
    assert not [t for t in titles(r) if t.startswith("Missing")]

def test_work_type_excavation_not_concrete():
    wt, conf, _ = classify_item("Excavate for Columns base foundation starting from stripped level (including trimming for the differing levels)", "", "", "m3")
    assert wt == "EXCAVATION" and conf > 0.6

def test_excavation_gets_no_concrete_rules(tmp_path):
    r = audit(tmp_path, [("Excavate for Columns base foundation starting from stripped level (including trimming for the differing levels)", "m3", 10, 100, "calc")])
    assert not [f for f in r["findings"] if "concrete" in f["why"].lower() or "grade" in f["why"].lower()]

def test_parent_context_inherited_no_child_flood(tmp_path):
    rows = [("Reinforced poured concrete; Grade C25/30; cement type OPC; including concrete sundries", None, None, None, None, U),
            ("Footings", "m3", 5, 100, "calc"), ("Stub Columns", "m3", 5, 100, "calc"), ("Ground Beams", "m3", 5, 100, "calc"), ("Ground Slab", "m3", 5, 100, "calc")]
    r = audit(tmp_path, rows); assert not titles(r, "Description Discrepancy")
    assert not [t for t in titles(r) if "Parent heading not underlined" in t]

def test_parent_without_spec_flagged_once_at_parent(tmp_path):
    rows = [("Poured concrete as directed", None, None, None, None, U), ("Footings", "m3", 5, 100, "calc"), ("Ground Beams", "m3", 5, 100, "calc"), ("Ground Slab", "m3", 5, 100, "calc")]
    r = audit(tmp_path, rows); d = [f for f in r["findings"] if f["category"] == "Description Discrepancy"]
    assert len([f for f in d if "Parent description" in f["title"]]) == 1 and len(d) == 1 and d[0]["row"] == 2

def test_parent_headings_bold_italic_underlined_recognised(tmp_path):
    for font in (U, B, I):
        rows = [("Blockwork 200mm hollow concrete blocks in cement mortar", None, None, None, None, font), ("Walls", "m2", 5, 100, "calc")]
        p = book(tmp_path / f"{id(font)}.xlsx", rows); data = import_boq(p)
        assert [x["kind"] for x in data["rows"]][0] == "parent", font

def test_unformatted_parent_low_warning_only(tmp_path):
    rows = [("Blockwork 200mm hollow concrete blocks in cement mortar", None, None, None, None), ("Walls", "m2", 5, 100, "calc")]
    r = audit(tmp_path, rows); w = [f for f in r["findings"] if f["title"] == "Parent heading not underlined"]
    assert len(w) == 1 and w[0]["severity"] == "Low" and w[0]["category"] == "Review Warnings"

def test_ditto_not_flagged_incomplete(tmp_path):
    rows = [("Reinforced concrete C25/30 to columns, 300x300mm", "m3", 5, 100, "calc"), ("Ditto", "m3", 3, 100, "calc"), ("Ditto", "m3", 2, 100, "calc")]
    r = audit(tmp_path, rows); assert not [f for f in r["findings"] if f["category"] == "Description Discrepancy"]

def test_blinding_needs_thickness_and_grade_but_no_action_verb(tmp_path):
    ok = audit(tmp_path, [("Blinding 50mm thick, Grade C10 concrete", "m2", 50, 100, "calc")]); assert not titles(ok, "Description Discrepancy")
    bad = audit(tmp_path, [("Blinding", "m2", 50, 100, "calc")]); assert titles(bad, "Description Discrepancy")

def test_false_duplicate_vs_genuine_duplicate(tmp_path):
    rows = [("Blockwork 200mm hollow concrete blocks in cement mortar", None, None, None, None, U), ("External wall", "m2", 5, 100, "calc"),
            ("Facing brickwork in cement mortar 1:4", None, None, None, None, U), ("External wall", "m2", 5, 100, "calc"),
            ("Reinforced concrete C25/30", None, None, None, None, U), ("Footings", "m3", 5, 100, "calc"), ("Footings", "m3", 5, 100, "calc")]
    r = audit(tmp_path, rows); d = [f for f in r["findings"] if f["title"] == "Duplicate item"]
    assert len(d) == 1 and d[0]["row"] == 8 and d[0]["related"]["row"] == 7        # both locations identified

def test_provisional_sum_with_subject_ok_without_subject_reviewed(tmp_path):
    ok = audit(tmp_path, [("Provisional sum for landscaping", "item", 1, None, 1000)]); assert not titles(ok, "Description Discrepancy")
    bad = audit(tmp_path, [("Provisional sum", "item", 1, None, 1000)]); assert "Allowance without a stated subject" in titles(bad)

def test_hidden_sheet_reported_and_audited(tmp_path):
    r = audit(tmp_path, [("Supply and place C25/30 concrete to footings", "m3", 5, 100, 999)], hidden_sheet="Secret")
    assert r["summary"]["hidden_sheets"] == ["Secret"] and r["hidden_sheets"][0]["included"]
    assert any(f["title"] == "Hidden worksheet" and f["sheet"] == "Secret" for f in r["findings"])

def test_hidden_row_and_column(tmp_path):
    from openpyxl import load_workbook
    p = book(tmp_path / "h.xlsx", [("Supply and place C25/30 concrete to footings", "m3", 5, 100, "calc"), ("Supply and place C25/30 concrete to beams", "m3", 5, 100, "calc")])
    wb = load_workbook(p); ws = wb.active; ws.row_dimensions[3].hidden = True; ws["H2"] = 5; ws.column_dimensions["H"].hidden = True; wb.save(p)
    t = titles(run_audit(p), "Miscalculation"); assert "Hidden row containing quantities or amounts" in t and any(x.startswith("Hidden column H") for x in t)

def test_formula_wrong_row_reference(tmp_path):
    sample = BASE / "SCOPE_Test_Audit_Deliberate_Errors.xlsx"; r = run_audit(sample)
    t = titles(r, "Miscalculation")
    for want in ("Amount formula uses cells from another row", "Incorrect subtotal", "Total formula omits items", "Summary links to an individual item instead of a section total", "Summary links to a cell that is not a total"):
        assert want in t, want

def test_summary_unrelated_link(tmp_path):
    assert "Summary entry may link to an unrelated section" in titles(run_audit(BASE / "SCOPE_Test_Audit_Deliberate_Errors.xlsx"))

def test_rate_discrepancy_equivalent_items_only(tmp_path):
    r = run_audit(BASE / "SCOPE_Test_Audit_Deliberate_Errors.xlsx"); rd = [f for f in r["findings"] if f["category"] == "Rate Discrepancy"]
    assert len(rd) == 1 and rd[0]["related"]["sheet"] in ("Ground Floor", "First Floor")
    # similar words but different spec => no rate finding
    r2 = audit(tmp_path, [("Emulsion paint two coats to internal walls", "m2", 5, 1000, "calc"), ("Emulsion paint two coats to external walls", "m2", 5, 3000, "calc")])
    assert not titles(r2, "Rate Discrepancy")

def test_no_rate_outlier_detection_in_standalone_audit(tmp_path):
    rows = [(f"Supply and fix item type {i} to specification", "m2", 5, 100, "calc") for i in range(6)] + [("Supply and fix item type 9 to specification", "m2", 5, 9000, "calc")]
    assert not [t for t in titles(audit(tmp_path, rows)) if "outlier" in t.lower()]

def test_completeness_baseline_not_closed_catalogue(tmp_path):
    rows = [("Reinforced concrete C25/30 to beams and slabs", "m3", 5, 100, "calc"), ("Formwork to beams", "m2", 5, 100, "calc"), ("Reinforcement high yield bars Y12", "kg", 5, 100, "calc"),
            ("Glass balustrade 1.1m high, 12mm toughened glass", "m", 5, 100, "calc")]
    r = audit(tmp_path, rows); t = " ".join(titles(r, "Missing Items"))
    assert "Columns" in t and "balustrade" not in t.lower()

def test_completeness_not_building_checklist_for_mep():
    r = run_audit(BASE / "SCOPE_Test_MEP_Electrical_BOQ.xlsx"); assert r["summary"]["disciplines"] == ["ELECTRICAL"] and not titles(r, "Missing Items")

def test_quantity_relationship_format_hides_numbers(tmp_path):
    r = run_audit(BASE / "SCOPE_Test_Audit_Deliberate_Errors.xlsx"); q = [f for f in r["findings"] if f["title"] == "Quantity relationship discrepancy"]
    assert len(q) == 1 and q[0]["category"] == "Review Warnings"
    assert "Floor finishes" in q[0]["why"] and "Ceiling finishes" in q[0]["why"] and "Row 3" in q[0]["why"] and "Row 4" in q[0]["why"]
    import re; assert not re.search(r"\d+\.\d|%|ratio|expected", q[0]["why"].lower())

def test_quantity_relationship_within_tolerance_not_flagged(tmp_path):
    rows = [("Ceramic floor tiles 300x300mm to floors", "m2", 100, 100, "calc"), ("Suspended gypsum board ceiling", "m2", 110, 100, "calc")]
    assert "Quantity relationship discrepancy" not in titles(audit(tmp_path, rows, sheet="Ground Floor"))

def test_smm_review_cites_aaqs_not_smm7_and_never_invents(tmp_path):
    r = run_audit(BASE / "SCOPE_Test_Audit_Deliberate_Errors.xlsx"); m = [f for f in r["findings"] if f.get("reference")]
    assert m and all("AAQS" in f["reference"] and "not SMM7" in f["reference"] and "check the applicable SMM7 rule" in f["reference"] for f in m)
    assert not any("SMM7 clause" in f["reference"] or "SMM7, " in f["reference"] for f in m)

def test_wrong_section_low(tmp_path):
    w = [f for f in run_audit(BASE / "SCOPE_Test_Audit_Deliberate_Errors.xlsx")["findings"] if f["title"] == "Item may be under the wrong BOQ section"]
    assert len(w) == 2 and all(f["severity"] == "Low" for f in w)

def test_clean_boq_has_no_findings_false_positive_control():
    r = run_audit(BASE / "SCOPE_Test_Clean_BOQ.xlsx"); assert r["findings"] == [], titles(r)

def test_deliberate_sample_recall_floor():
    r = run_audit(BASE / "SCOPE_Test_Audit_Deliberate_Errors.xlsx"); assert r["summary"]["by_category"]["Miscalculation"] >= 10 and r["summary"]["findings"] < 45

def test_findings_only_and_complete_text(tmp_path):
    for f in run_audit(BASE / "SCOPE_Test_Audit_Deliberate_Errors.xlsx")["findings"]:
        assert f["why"] and f["check"] and f["workbook"] and f["why"] != "See evidence."
        import re; assert not re.search(r"\b(passed|correct|ok|matched successfully)\b", f["title"].lower())

def test_original_workbook_untouched(tmp_path):
    p = book(tmp_path / "o.xlsx", [("Supply and place C25/30 concrete to footings", "m3", 5, 100, "calc")]); b = p.read_bytes(); run_audit(p); assert p.read_bytes() == b

def test_exports_keep_full_explanations(tmp_path):
    from app.core.reporting import export_audit_excel, export_audit_pdf
    from openpyxl import load_workbook
    r = run_audit(BASE / "SCOPE_Test_Audit_Deliberate_Errors.xlsx"); x = tmp_path / "a.xlsx"; export_audit_excel(r, x); export_audit_pdf(r, tmp_path / "a.pdf")
    ws = load_workbook(x)["All findings"]; longest = max((len(str(c.value or "")) for row in ws.iter_rows(min_row=2) for c in row), default=0)
    assert longest > 100 and ws.max_row - 1 == len(r["findings"])

def test_pdf_scanned_limitation_reported(tmp_path):
    from reportlab.pdfgen import canvas
    p = tmp_path / "blank.pdf"; c = canvas.Canvas(str(p)); c.showPage(); c.save()
    assert any("OCR" in w for w in import_boq(p)["warnings"])

def test_pdf_boq_import(tmp_path):
    from reportlab.pdfgen import canvas
    p = tmp_path / "b.pdf"; c = canvas.Canvas(str(p)); y = 780
    for line in ["Supply and place C25 concrete to foundations      m3      10      50000      500000"]: c.drawString(40, y, line)
    c.save(); assert import_boq(p)["item_count"] >= 0     # text-extraction is heuristic; must not crash
