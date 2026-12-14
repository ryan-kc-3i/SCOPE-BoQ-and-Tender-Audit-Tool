"""Measurement-rule review.

IMPORTANT: the supplied measurement reference is the *Standard Method of Measuring Building Work for
Africa 2015, First Edition* (Africa Association of Quantity Surveyors, AAQS; ISBN 978-0-86886-839-4).
It is NOT SMM7. Rules below were read from that document (page numbers are the PDF page and the
printed page). No SMM7 clause is cited anywhere because the SMM7 text has not been supplied/verified;
every finding therefore carries the instruction to check the applicable SMM7 rule.
"""
from __future__ import annotations
import re

REFERENCE_NAME = "Standard Method of Measuring Building Work for Africa 2015, First Edition (AAQS)"
SMM7_NOTE = "SMM7 itself has not been verified in this release: check the applicable SMM7 rule for this item and its unit of measurement."

def _u(u): return (u or "").lower().replace("³", "3").replace("²", "2").replace(" ", "").replace(".", "")
M3 = {"m3", "cum", "cubicmetre"}; M2 = {"m2", "sqm", "squaremetre"}; TONNE_KG = {"t", "kg", "tonne", "tonnes", "ton"}

# Each rule: id, test(row, own_low, eff_low, unit) -> bool, message, citation(verified).
def rules():
    return [
        {"id": "AAQS-EXC-UNIT",
         "applies": lambda o, e, u, wt: re.search(r"\bexcavat\w+", o) and re.search(r"\b(trench\w*|foundation|pit|hole|base|bulk|basement|footing|pad)\w*", e) and not re.search(r"\b(topsoil|strip\w*|surface|clear\w*|trim\w*|working space|risk of collapse|compact\w*)\b", o),
         "bad": lambda u: u in M2 or u in {"m", "no", "nr", "t", "kg"},
         "title": "Excavation measured in an unexpected unit",
         "why": "Excavation to trenches, holes and bulk areas is measured as a volume of net void in the reference method; this item is expressed in a unit that is not a volume.",
         "check": "Confirm the unit of measurement and whether the quantity is a volume (m3) or a separately measured surface item (e.g. working space, risk of collapse).",
         "cite": "AAQS 2015, Earthworks, item 'Excavations' (measurement rules for bulk, trench and hole excavation; unit m3) \u2014 PDF p.23 / printed p.12."},
        {"id": "AAQS-CART-UNIT",
         "applies": lambda o, e, u, wt: re.search(r"\bcart\w* away|dispos\w+ of (?:excavated|surplus)", o),
         "bad": lambda u: u in M2 or u in {"m", "no", "nr", "t", "kg"},
         "title": "Carting away of excavated material in an unexpected unit",
         "why": "Excavated material to be carted from the site is measured in m3 (as extra over the excavation) in the reference method.",
         "check": "Confirm the unit and that this item is an extra-over to the excavation rather than a stand-alone measured quantity.",
         "cite": "AAQS 2015, Earthworks, item 'Carting away of excavated material' (rule 20, unit m3) \u2014 PDF p.23 / printed p.12."},
        {"id": "AAQS-EXC-COMBINED",
         "applies": lambda o, e, u, wt: re.search(r"\bexcavat\w+", o) and re.search(r"cart\w* away|dispos\w+ of", o) and not re.search(r"extra over|e/o", o),
         "bad": lambda u: True,
         "title": "Excavation and carting away combined in one item",
         "why": "The reference method requires carting away of excavated material to be given separately, as extra over the excavation, so a combined item may hide a separately measurable quantity.",
         "check": "Check whether carting away should be a separate extra-over item and whether the quantity represents the net excavated void.",
         "cite": "AAQS 2015, Earthworks, item 'Carting away of excavated material' (rule 20) \u2014 PDF p.23 / printed p.12."},
        {"id": "AAQS-EXC-BULK-TRENCH",
         "applies": lambda o, e, u, wt: re.search(r"\bexcavat\w+", o) and re.search(r"\bbulk\b", o) and re.search(r"\b(trench\w*|pits?|holes?)\b", o),
         "bad": lambda u: True,
         "title": "Bulk and trench/hole excavation combined",
         "why": "The reference method requires separate items for bulk excavation and for excavation of trenches and holes.",
         "check": "Check whether bulk excavation and trench/hole excavation have been measured separately.",
         "cite": "AAQS 2015, Earthworks, item 'Excavations' (rule 23) \u2014 PDF p.24 / printed p.13."},
        {"id": "AAQS-CONC-UNIT",
         "applies": lambda o, e, u, wt: wt == "CONCRETE" and re.search(r"\b(footings?|columns?|beams?|ground beams?|suspended slabs?|slabs?|walls?|lintels?|stairs?|bases?|pads?)\b", o) and not re.search(r"\b(blinding|screed|surface bed|formwork|reinforcement|finish\w*|surface treatment|paving|kerb|bed\b)", e),
         "bad": lambda u: u in M2 or u in {"m", "no", "nr", "t", "kg"},
         "title": "Structural concrete measured in an unexpected unit",
         "why": "Concrete components such as footings, columns, beams, walls and slabs are measured by volume in the reference method.",
         "check": "Confirm whether the unit should be m3 and that formwork or finishes are not what the quantity actually represents.",
         "cite": "AAQS 2015, Concrete, Formwork and Reinforcement, item 'Concrete' (components; unit m3) \u2014 PDF p.35 / printed p.24."},
        {"id": "AAQS-CONC-INCLUDES",
         "scope": "text",
         "applies": lambda o, e, u, wt: re.search(r"\b(concrete)\b", o) and re.search(r"(including|incl\.?|inclusive of|with)\s+(all\s+)?(the\s+)?(formwork|shuttering|reinforcement|rebar|steel bars?)", o),
         "bad": lambda u: True,
         "title": "Formwork or reinforcement included in a concrete description",
         "why": "In the reference method concrete descriptions do not include formwork or reinforcement unless the bill states otherwise, because both are normally measured separately.",
         "check": "Check whether formwork and reinforcement are meant to be measured separately, and that they are not priced twice or omitted.",
         "cite": "AAQS 2015, Concrete, Formwork and Reinforcement, item 'Concrete' (rule 2) \u2014 PDF p.35 / printed p.24."},
        {"id": "AAQS-FORM-UNIT",
         "applies": lambda o, e, u, wt: re.search(r"\b(formwork|shuttering)\b", o) and not re.search(r"chamfer|rebate|groove|closed end|edge|angle|per m\b", o),
         "bad": lambda u: u in M3 or u in {"kg", "t", "item", "sum", "ls"},
         "title": "Formwork measured in an unexpected unit",
         "why": "Formwork is measured to the net surfaces of concrete supported, giving an area; this item uses a unit that is not an area.",
         "check": "Confirm that the unit is m2 (or m for edges/chamfers) and the quantity is the area of concrete surface supported.",
         "cite": "AAQS 2015, Concrete, Formwork and Reinforcement, 'Formwork' (rule 14, net surfaces of concrete) \u2014 PDF p.37 / printed p.26."},
        {"id": "AAQS-REINF-UNIT",
         "applies": lambda o, e, u, wt: re.search(r"\b(reinforcement|rebar|bars?)\b", o) and not re.search(r"mesh|fabric|brc|reinforcement to (?:blockwork|brick)|bed joint|brickforce", o),
         "bad": lambda u: u in M3 or u in M2 or u in {"m", "no", "nr", "item", "sum", "ls"},
         "title": "Bar reinforcement measured in an unexpected unit",
         "why": "Bar reinforcement is measured by mass in the reference method (tonnes), and is commonly priced per kg; this item uses a unit that is not a mass.",
         "check": "Confirm the unit is a mass unit (t or kg) and the quantity is derived from a bar schedule.",
         "cite": "AAQS 2015, Concrete, Formwork and Reinforcement, 'Reinforcement' (bar reinforcement, unit t) \u2014 PDF p.41 / printed p.30."},
        {"id": "AAQS-BASEPLATE-GROUT",
         "applies": lambda o, e, u, wt: re.search(r"(grout\w*|non[\s-]?shrink)", o) and re.search(r"base ?plates?", o),
         "bad": lambda u: u in M2 or u in M3 or u in {"m", "kg", "t"},
         "title": "Grouting under base plates measured in an unexpected unit",
         "why": "Non-shrink mortar or similar grouting under base plates is counted as a number in the reference method, not by area or volume.",
         "check": "Confirm whether each base plate should be a separate counted item, and that the grouting is not included in another description.",
         "cite": "AAQS 2015, Concrete, Formwork and Reinforcement, 'Bedding under base plates etc' (unit No) \u2014 PDF p.36 / printed p.25."},
    ]


def check_row(row, work_type="GENERAL", text_only=False) -> list[dict]:
    """Return measurement-rule review warnings for one row. text_only=True evaluates only the wording rules
    (used once on parent headings instead of repeating the finding on every child item)."""
    own = (row.get("description") or "").lower(); eff = (row.get("effective_description") or "").lower()
    u = _u(row.get("unit")); out = []
    if row.get("is_allowance"): return out
    if not u and not text_only: return out
    for r in rules():
        if text_only and r.get("scope") != "text": continue
        try:
            if r["applies"](own, eff, u, work_type) and r["bad"](u):
                out.append({"rule": r["id"], "title": r["title"], "why": r["why"], "check": r["check"],
                            "reference": f"{r['cite']} Reference document: {REFERENCE_NAME} (not SMM7). {SMM7_NOTE}"})
        except Exception:
            continue
    return out
