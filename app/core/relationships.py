"""Quantity-relationship library (Review Warnings).

Only relationships with a defensible expected proportion are included. Each entry carries its own
expected proportion (B / A) and rationale. Tolerance principle: flag when the observed proportion
deviates by more than 25% *relative to that expected proportion* (not a universal ratio).
Skirting-to-wall and reinforcement-density are deliberately NOT included (no reliable single
expected relationship). Numbers are kept internal; user-facing text names the items only.
"""
from __future__ import annotations
import re

TOLERANCE = 0.25

def _m(*pats):
    comp = [re.compile(p, re.I) for p in pats]
    return lambda text: any(c.search(text) for c in comp)

ROLES = {
    "Floor finishes": (_m(r"\bfloor (?:finish|tiles?|tiling|covering)", r"\b(?:ceramic|porcelain|terrazzo|vinyl|granite|marble|quarry) (?:floor )?tiles?\b(?!.*wall)", r"\bflooring\b", r"\bfloor\b.*\b(?:tiles?|terrazzo|vinyl|carpet|granite)\b"), _m(r"\bskirting", r"\bwall tiles?", r"\bscreed", r"\bbedding", r"\bsand\b", r"\bpaving", r"\bcement and sand")),
    "Ceiling finishes": (_m(r"\bceilings?\b(?!.*(?:tiles? to walls))"), _m(r"\bpaint", r"\bpainting", r"\bcornice", r"\bhangers?")),
    "Floor screed": (_m(r"\bfloor screed", r"\bscreed(?:ed|ing)? to floors?", r"\bcement[\s-]sand screed.*floor", r"\bscreed\b.*\bfloors?\b"), _m(r"\broof", r"\bfalls", r"\bskirting")),
    "Tile bedding": (_m(r"\btile bedding", r"\bbedding (?:for|to) tiles", r"\btile adhesive"), _m(r"\bpaving")),
    "Floor tiling": (_m(r"\bfloor tiling", r"\bfloor tiles?\b"), _m(r"\bwall")),
    "Sand bedding": (_m(r"\bsand bedding", r"\bbedding sand", r"\bsand backing"), _m(r"\btile")),
    "Paving": (_m(r"\bpaving", r"\binterlocking (?:paving )?blocks?", r"\bcabro"), _m(r"\bkerb", r"\bedge restraint", r"\bbedding")),
    "Internal wall plaster": (_m(r"\b(?:internal )?(?:wall )?(?:plaster|plastering|render\w*)\b.*\b(?:internal|wall)s?\b", r"\binternal (?:wall )?(?:plaster|render)"), _m(r"\bexternal", r"\bceiling", r"\bcolumn", r"\bbeam")),
    "Internal wall paint": (_m(r"\b(?:internal )?(?:wall )?paint\w*.*\b(?:internal|wall)s?\b", r"\binternal (?:wall )?paint", r"\bemulsion.*wall"), _m(r"\bexternal", r"\bceiling", r"\bcolumn", r"\bbeam", r"\bdoor", r"\bwindow")),
    "External wall render": (_m(r"\bexternal.*(?:plaster|render)", r"\b(?:plaster|render)\w*.*\bexternal"), _m(r"\bpaint")),
    "External wall paint": (_m(r"\bexternal.*paint", r"\bpaint\w*.*\bexternal"), _m(r"\bplaster", r"\brender")),
    "Roof screed": (_m(r"\broof.*screed", r"\bscreed.*\broof"), _m(r"\bwaterproof")),
    "Roof waterproofing": (_m(r"\broof.*(?:waterproof|membrane)", r"\b(?:waterproof|membrane).*\broof"), _m(r"\bscreed")),
}
# expected proportion B/A, scope, rationale
RELATIONS = [
    {"name": "Floor finishes vs ceiling finishes", "a": "Floor finishes", "b": "Ceiling finishes", "expected": 1.0, "scope": "same_sheet",
     "why": "Ceilings usually cover areas comparable to the floors below them on the same level."},
    {"name": "Floor screed vs floor finishes", "a": "Floor screed", "b": "Floor finishes", "expected": 1.0, "scope": "same_sheet",
     "why": "Floor finishes are normally laid over screeded floor areas on the same level."},
    {"name": "Tile bedding vs floor tiling", "a": "Tile bedding", "b": "Floor tiling", "expected": 1.0, "scope": "same_sheet",
     "why": "Tiles are bedded over the area they cover."},
    {"name": "Sand bedding vs paving", "a": "Sand bedding", "b": "Paving", "expected": 1.0, "scope": "same_sheet",
     "why": "Paving is laid on a bed of the same plan area."},
    {"name": "Internal wall plaster vs internal wall paint", "a": "Internal wall plaster", "b": "Internal wall paint", "expected": 1.0, "scope": "same_sheet",
     "why": "Plastered internal wall surfaces are normally the surfaces that are painted."},
    {"name": "External wall render vs external wall paint", "a": "External wall render", "b": "External wall paint", "expected": 1.0, "scope": "same_sheet",
     "why": "Rendered external surfaces are normally the surfaces that are painted."},
    {"name": "Roof screed vs roof waterproofing", "a": "Roof screed", "b": "Roof waterproofing", "expected": 1.0, "scope": "same_sheet",
     "why": "A waterproofing layer follows the screeded roof area."},
]
TYPICAL_FLOOR = re.compile(r"\b(first|second|third|fourth|fifth|typical|1st|2nd|3rd|4th|5th|upper)\b.*\b(floor)\b|\b(floor)\s*[1-9]\b", re.I)
SAME_FLOOR_ROLES = ["Floor finishes", "Ceiling finishes"]
UNITS_OK = {"m2", "sqm"}

def _u(u): return (u or "").lower().replace("²", "2").replace(" ", "").replace(".", "")

def role_of(text: str, own: str) -> str | None:
    for role, (inc, exc) in ROLES.items():
        if inc(text) and not exc(own or text):
            return role
    return None

def evaluate(rows) -> list[dict]:
    """rows: audit rows (kind=='item'). Returns warnings with exact locations; numbers stay internal."""
    per_sheet = {}
    for r in rows:
        if r.get("kind") != "item" or r.get("is_allowance") or r.get("quantity") in (None, 0): continue
        if _u(r.get("unit")) not in UNITS_OK: continue
        text = r.get("effective_description") or r.get("description", "")
        role = role_of(text, r.get("description", ""))
        if role: per_sheet.setdefault(r["sheet"], {}).setdefault(role, []).append(r)
    out = []
    for sheet, roles in per_sheet.items():
        for rel in RELATIONS:
            A, B = roles.get(rel["a"]), roles.get(rel["b"])
            if not A or not B: continue
            qa = sum(x["quantity"] for x in A); qb = sum(x["quantity"] for x in B)
            if qa <= 0 or qb <= 0: continue
            observed = qb / qa
            dev = abs(observed - rel["expected"]) / rel["expected"]
            if dev > TOLERANCE:
                a0, b0 = max(A, key=lambda x: x["quantity"]), max(B, key=lambda x: x["quantity"])
                out.append({"a": a0, "b": b0, "a_rows": [x["row"] for x in A], "b_rows": [x["row"] for x in B], "relation": rel["name"],
                            "role_a": rel["a"], "role_b": rel["b"], "sheet": sheet, "_internal_deviation": dev})
    # comparable (typical) floors: same role should have comparable totals across sheets
    typical = {s: r for s, r in per_sheet.items() if TYPICAL_FLOOR.search(s)}
    if len(typical) >= 2:
        for role in SAME_FLOOR_ROLES:
            tot = {s: sum(x["quantity"] for x in rr[role]) for s, rr in typical.items() if role in rr}
            if len(tot) < 2: continue
            vals = sorted(tot.values()); med = vals[len(vals) // 2]
            for s, v in tot.items():
                if med > 0 and abs(v - med) / med > TOLERANCE:
                    ref_sheet = next(k for k, x in tot.items() if k != s and abs(x - med) / med <= TOLERANCE) if any(k != s and abs(x - med) / med <= TOLERANCE for k, x in tot.items()) else None
                    if not ref_sheet: continue
                    a0 = max(typical[ref_sheet][role], key=lambda x: x["quantity"]); b0 = max(typical[s][role], key=lambda x: x["quantity"])
                    out.append({"a": a0, "b": b0, "a_rows": [x["row"] for x in typical[ref_sheet][role]], "b_rows": [x["row"] for x in typical[s][role]],
                                "relation": f"{role} across comparable floors", "role_a": role, "role_b": role, "sheet": s, "_internal_deviation": abs(v - med) / med})
    return out
