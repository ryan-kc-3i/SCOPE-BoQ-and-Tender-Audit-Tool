from pathlib import Path
from tests.helpers import book
from app.core.tender import evaluate_tenders
from app.core import tender_extras as X
from tests.test_core import make_boq

def bids(tmp_path, specs):
    out = []
    for n, kw in specs.items():
        p = tmp_path / f"{n}.xlsx"; make_boq(p, **kw); out.append({"name": n, "path": str(p)})
    return out

def test_bidder_matching_rate_difference_and_cost_driver(tmp_path):
    r = evaluate_tenders(bids(tmp_path, {"A": {}, "B": {"rate_factor": 1.2}, "C": {"qty_factor": 1.1}}))
    assert r["summary"]["matched_groups"] == 6 and r["summary"]["benchmark_bidder"] == "A" and r["cost_drivers"]
    for x in r["cost_drivers"]:   # symmetric decomposition reconciles per matched item
        assert abs(x["rate_effect"] + x["quantity_effect"] - x["total_difference"]) < 0.02
        assert abs(x["rate_effect"] - (x["bidder_rate"] - x["benchmark_rate"]) * (x["bidder_qty"] + x["benchmark_qty"]) / 2) < 0.02
        assert abs(x["quantity_effect"] - (x["bidder_qty"] - x["benchmark_qty"]) * (x["bidder_rate"] + x["benchmark_rate"]) / 2) < 0.02

def test_total_reconciliation_residual_zero(tmp_path):
    r = evaluate_tenders(bids(tmp_path, {"A": {}, "B": {"rate_factor": 1.1, "bad_amount": True}, "C": {"qty_factor": 1.2}}))
    for x in r["reconciliation"]: assert abs(x["residual"]) < 0.05, x
    b = next(x for x in r["reconciliation"] if x["bidder"] == "B"); assert b["recorded_amount_differences"] != 0

def test_missing_items_unpriced_units_descriptions(tmp_path):
    full = [("Supply and place C25 concrete to foundations", "m3", 10, 1000, "calc"), ("Supply and fix reinforcement steel bars grade 500", "kg", 100, 10, "calc"), ("Construct 150mm concrete block walling", "m2", 50, 100, "calc"), ("Supply and lay sand bedding to paving", "m2", 20, 50, "calc")]
    b = [full[0], ("Supply and fix reinforcement steel bars grade 500", "t", 1, 10000, "calc"), ("Construct 200mm concrete block walling", "m2", 50, 100, "calc"), ("Supply and lay sand bedding to paving", "m2", 20, None, None)]
    c = full[:3]
    paths = [book(tmp_path / f"{n}.xlsx", rows) for n, rows in (("A", full), ("B", b), ("C", c))]
    r = evaluate_tenders([{"name": n, "path": str(p)} for n, p in zip("ABC", paths)])
    assert any(x["bidder"] == "C" and "sand bedding" in x["item"].lower() for x in r["missing_items"])
    assert any(x["bidder"] == "B" and "sand bedding" in x["item"].lower() for x in r["unpriced_items"])
    assert r["unit_mismatches"] and any(x["bidder"] == "B" and "150" in x["reference"] + x["bidder_text"] for x in r["description_changes"])

def test_related_quantities_still_flagged(tmp_path):
    r = evaluate_tenders(bids(tmp_path, {"A": {}, "B": {"include_link": False}})); assert any(x["flagged"] for x in r["linked_quantities"])

def test_rate_outliers_only_in_tender_with_three_bidders(tmp_path):
    rows = lambda rate: [("Supply and place C25 concrete to foundations", "m3", 10, rate, "calc"), ("Supply and fix reinforcement steel bars", "kg", 100, 10, "calc")]
    ps = [book(tmp_path / f"{n}.xlsx", rows(rt)) for n, rt in (("A", 1000), ("B", 1050), ("C", 3000))]
    r = evaluate_tenders([{"name": n, "path": str(p)} for n, p in zip("ABC", ps)])
    assert [x["bidder"] for x in r["rate_outliers"]] == ["C"] and r["rate_outliers"][0]["direction"] == "Abnormally high"

def test_unbalanced_front_loading_indicator(tmp_path):
    def rows(early_mult): return [(f"Early work item number {i} to specification {i}", "m2", 10, 100 * early_mult, "calc") for i in range(4)] + [(f"Later work item number {i} to specification {i}", "m2", 10, 100, "calc") for i in range(4, 12)]
    ps = [book(tmp_path / f"{n}.xlsx", rows(m)) for n, m in (("A", 1), ("B", 1), ("C", 4))]
    r = evaluate_tenders([{"name": n, "path": str(p)} for n, p in zip("ABC", ps)])
    assert any(x["bidder"] == "C" and "front-loading" in x["indicator"] for x in r["unbalanced"])

def test_normalisation_records_assumptions_and_does_not_auto_correct(tmp_path):
    r = evaluate_tenders(bids(tmp_path, {"A": {}, "B": {"bad_amount": True}}), commercial={"A": {"tax_included": True, "tax_rate_pct": 18, "discount_pct": 5}, "B": {"tax_included": False}})
    n = {x["bidder"]: x for x in r["normalised"]}; assert n["B"]["adjustments"] == [] and n["B"]["normalised_total"] == n["B"]["as_submitted"]
    assert {a["type"] for a in n["A"]["adjustments"]} >= {"Discount 5%", "Remove tax (18%)"} and r["normalisation_assumptions"]
    r2 = evaluate_tenders(bids(tmp_path, {"A": {}, "B": {"bad_amount": True}}), options={"apply_arithmetic_corrections": True})
    assert any("Arithmetic correction" in a["type"] for x in r2["normalised"] for a in x["adjustments"])

def test_commercial_flags_and_limitations(tmp_path):
    r = evaluate_tenders(bids(tmp_path, {"A": {}, "B": {}}), commercial={"A": {"exclusions": "Excludes dewatering"}})
    assert any(x["area"] == "Exclusion" for x in r["commercial_flags"]) and "does not decide contract award" in r["limitations"] and r["risk_register"]

def test_tender_limits(tmp_path):
    import pytest
    with pytest.raises(ValueError): evaluate_tenders(bids(tmp_path, {"A": {}}))
    with pytest.raises(ValueError): evaluate_tenders([{"name": f"B{i}", "path": str(tmp_path / "x.xlsx")} for i in range(11)])
