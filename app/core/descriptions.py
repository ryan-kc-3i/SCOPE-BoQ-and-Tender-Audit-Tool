"""Contractor-oriented description assessment.

Question asked of every effective description (parent heading + child text):
  "Could a competent contractor understand the work, identify materials, specification and
   workmanship, and build a reliable rate?"
Attributes are detected in ANY order. Work types only demand what a contractor really needs.
"""
from __future__ import annotations
import re
from .classify import has_implied_action

ACTION_RE = re.compile(r"\b(supply|provide|furnish|install\w*|fix\w*|erect\w*|construct\w*|lay(?:ing)?|place\w*|cast\w*|pour\w*|excavat\w*|dig|fill\w*|backfill\w*|compact\w*|cart\w*|remove\w*|demolish\w*|apply\w*|paint\w*|plaster\w*|render\w*|screed\w*|bed(?:ded)?|build\w*|form\w*|cut\w*|drill\w*|connect\w*|test\w*|prepare\w*|treat\w*|seal\w*|finish\w*|mobili[sz]e|set\w*|break\w*|clear\w*|strip\w*|hang|fit\w*|weld\w*|bolt\w*|cure\w*|trowel\w*|grout\w*)\b", re.I)
MATERIAL_RE = re.compile(r"\b(concrete|cement|mortar|sand|gravel|hardcore|murram|stone|block\w*|brick\w*|timber|wood|steel|iron|aluminium|aluminum|alu\b|galvanised|galvanized|zinc|copper|pvc|upvc|hdpe|ppr|glass|ceramic|porcelain|terrazzo|granite|marble|vinyl|plywood|mdf|gypsum|plasterboard|bitumen\w*|paint|emulsion|polythene|geotextile|bar|bars|mesh|fabric|reinforcement|tiles?|roofing sheets?|iron sheets?|ppgi|mild steel|high yield|epoxy|screed|lime|asphalt|tarmac|fibre ?glass|rubber|laminate|veneer|oak|mahogany|pine|cypress|eucalyptus)\b", re.I)
SPEC_RE = re.compile(r"\b(c\d{2}(?:/\d{2})?|grade\s*\w+|class\s*\w+|type\s*\w+|bs\s*\d+|en\s*\d+|iso\s*\d+|astm|as specified|as scheduled|per specification|to specification|to drawing|as per drawing|ref(?:er(?:ence)?)?\.?\s*(?:to)?\s*\w*\d|\d\s*:\s*\d(?:\s*:\s*\d)?|n/mm2|n/mm²|mpa|opc|ordinary portland|portland|y\d{1,2}|r\d{1,2}|high yield|mild steel|brc|a\d{3}|fair face|rough|smooth|two coats?|\d\s*coats?|coats?|polished|matt|gloss|water[\s-]?proof|fire[\s-]?rated|\d+\s*hour|compacted|selected|approved|colou?r|sealed|sheen|vinyl|pressure treated|treated|anodi[sz]ed|powder coated|galvani[sz]ed|stainless)\b", re.I)
DIM_RE = re.compile(r"(\d+(?:[.,]\d+)?\s*(?:mm|cm|m|mm2|m2|m3|kg|kn|kva|kw|a|v|amp|inch|in|\"|×|x)\b|\b\d+\s*[x×]\s*\d+|dia(?:meter)?\.?\s*\d+|\d+\s*(?:thick|thk|deep|wide|high|long|diameter)|not exceeding|exceeding|average|thickness|depth|height|width|\d+\s*mm|\bdn\s*\d+|\bø\s*\d+)", re.I)
WORKMANSHIP_RE = re.compile(r"\b(in cement mortar|cement mortar|jointed|bedded|bed\b|fixed|laid|bonded|pointed|flush|finished|trowelled|floated|screwed|bolted|welded|sealed|compacted|cured|vibrated|stretcher bond|English bond|in layers|to falls|to levels|including (?:all )?(?:jointing|fixing|bedding|cutting|waste))\b", re.I)
ACCESSORY_RE = re.compile(r"\b(including|inclusive|incl\.?|complete with|together with|with all|accessories|ironmongery|fixings|sundries|jointing|brackets|gaskets|fittings|waste|cutting|trimming|making good|testing|curing|striking|plant|shoring)\b", re.I)
ELEMENT_RE = re.compile(r"\b(foundations?|footings?|bases?|columns?|beams?|slabs?|walls?|stairs?|lintels?|roofs?|floors?|ceilings?|doors?|windows?|frames?|trenches|pits?|sumps?|drains?|pipes?|tanks?|manholes?|balustrades?|kerbs?|paving|channels?|ramps?|surfaces?|screed|sills?|plinths?|ground beams?|stub columns?|retaining|apron|parapet)\b", re.I)
PLACEHOLDER_RE = re.compile(r"\b(tbc|tbd|to be confirmed|to be advised|xxx+|\?{2,}|as required|as directed|as necessary|miscellaneous|misc\.?|sundries|various|etc\.?|and the like|or similar|or equivalent)\b", re.I)
ALLOWANCE_RE = re.compile(r"\b(provisional sum|prime cost|p\.?c\.? sum|pc sum|lump[\s-]?sum|day[\s-]?works?|contingenc\w*|allowance|provisional)\b", re.I)
REF_ONLY_RE = re.compile(r"\b(as specified|as scheduled|per specification|per drawing|as per drawing|as drawing|refer to|ref\.? to|to engineer'?s|according to specification)\b", re.I)
STRIP_ALLOW_RE = re.compile(r"\b(provisional|sum|prime|cost|pc|p\.c\.|lump|dayworks?|daywork|contingenc\w*|allowance|for|of|a|the|an|to|be|item|allow|include|included|amount|and|as|by|in)\b|[^a-z ]", re.I)

# What a contractor needs, by work type. Keys are attribute names checked in order of importance.
REQUIRED = {
    "EXCAVATION": ["depth_or_level"],
    "FILLING": ["material", "compaction_or_thickness"],
    "CONCRETE": ["grade_or_mix"],            # blinding/screed additionally need thickness (handled below)
    "FORMWORK": ["element"],
    "REINFORCEMENT": ["grade_or_size"],
    "MASONRY": ["unit_type", "thickness"],
    "WATERPROOFING": ["system"],
    "ROOFING": ["material", "profile_or_gauge"],
    "PLASTERING": ["thickness_or_coats"],
    "PAINTING": ["paint_type"],
    "FLOOR_WALL_FINISH": ["finish_type", "size_or_bedding"],
    "CEILING": ["material"],
    "DOORS": ["material", "size"],
    "WINDOWS": ["material", "size"],
    "METALWORK": ["material"],
    "JOINERY": ["material"],
    "PLUMBING": ["size_or_type"],
    "ELECTRICAL": ["size_or_rating"],
    "DRAINAGE": ["size_or_type"],
    "EXTERNAL_WORKS": ["material"],
    "PRELIMINARIES": [],
    "GENERAL": [],
}
NICE = {"depth_or_level": "depth stage or starting level of the excavation", "grade_or_mix": "concrete grade or mix (e.g. C25/30 or 1:2:4)",
        "grade_or_size": "steel grade and/or bar size (e.g. Y12, high yield)", "unit_type": "type of block/brick/stone", "thickness": "thickness (mm)",
        "system": "waterproofing/DPC system or material", "material": "material", "profile_or_gauge": "profile, gauge or thickness",
        "thickness_or_coats": "thickness or number of coats", "paint_type": "type of paint/finish and number of coats", "finish_type": "type of tile/finish",
        "size_or_bedding": "size and bedding/fixing method", "size": "size/dimensions or schedule reference", "size_or_type": "size and type/material",
        "size_or_rating": "size, rating or type", "element": "the element being formed", "compaction_or_thickness": "layer thickness or compaction requirement"}


def _attrs(t: str, wt: str):
    low = t.lower()
    a = {}
    a["action"] = bool(ACTION_RE.search(t)) or has_implied_action(t)
    a["element"] = bool(ELEMENT_RE.search(t))
    a["material"] = bool(MATERIAL_RE.search(t))
    a["spec"] = bool(SPEC_RE.search(t))
    a["dimension"] = bool(DIM_RE.search(t))
    a["workmanship"] = bool(WORKMANSHIP_RE.search(t))
    a["accessories"] = bool(ACCESSORY_RE.search(t))
    a["referenced"] = bool(REF_ONLY_RE.search(t)) or bool(re.search(r"\b(bs|en|iso|astm|sans|us|ks)\s*\d+", low))
    a["grade_or_mix"] = bool(re.search(r"\b(c\d{2}(?:/\d{2})?|grade\s*[\w/]+|class\s*[\w/]+|\d\s*:\s*\d(?:\s*:\s*\d)?|n/mm2|n/mm²|mpa|\d+\s*n/mm)", low))
    a["grade_or_size"] = bool(re.search(r"\b(y\d{1,2}|r\d{1,2}|t\d{1,2}|grade\s*\d+|high yield|mild steel|\d+\s*mm|brc|a\d{3}|bs\s*4449|bs\s*4483|fabric|mesh)\b", low))
    a["depth_or_level"] = bool(re.search(r"(depth|deep|not exceeding|exceeding|stripped level|ground level|formation level|reduced level|\blevel\b|\brl\b|starting from|from .*level|average|\d+\s*m\b)", low))
    a["unit_type"] = bool(re.search(r"\b(block\w*|brick\w*|stone|hollow|solid|clay|concrete block|fired)\b", low))
    a["thickness"] = bool(re.search(r"(\d+\s*mm|\d+\s*cm|thick|thk|\b(?:100|150|200|225|230|250)\b)", low))
    a["system"] = bool(re.search(r"(bitumen\w*|polythene|pvc|membrane|dpc|dpm|epoxy|cementitious|torch|felt|liquid|waterstop|tanking|brush|coating|\d+\s*(?:micron|gauge|mm))", low))
    a["profile_or_gauge"] = bool(re.search(r"(gauge|g\d{2}|\d+\s*mm|\d+\s*micron|box profile|corrugated|ibr|tile profile|longspan|\d+\.\d+\s*mm|0\.\d)", low))
    a["thickness_or_coats"] = bool(re.search(r"(\d+\s*mm|\d+\s*coats?|two coats?|three coats?|single coat|coats?|thick|thk|\d\s*:\s*\d)", low))
    a["paint_type"] = bool(re.search(r"(emulsion|enamel|gloss|matt|silk|vinyl|oil|water[\s-]?based|textured|primer|undercoat|distemper|acrylic|weathershield|epoxy|varnish|lacquer|stain|coats?)", low))
    a["finish_type"] = bool(re.search(r"(ceramic|porcelain|terrazzo|granite|marble|vinyl|laminate|quarry|mosaic|slate|tiles?|cabro|stone|carpet|timber)", low))
    a["size_or_bedding"] = bool(re.search(r"(\d+\s*[x×]\s*\d+|\d+\s*mm|bedded|adhesive|mortar|screed|grout|as scheduled|laid)", low))
    a["size"] = bool(re.search(r"(\d+\s*[x×]\s*\d+|\d+\s*mm|\d+\.\d+\s*m|schedule|ref\.?\s*\w?\d|\b[dw]\d{1,3}\b|as drawing|as per drawing|drawing)", low))
    a["size_or_type"] = bool(re.search(r"(\d+\s*mm|\d+\s*(?:inch|in)\b|dn\s*\d+|ø\s*\d+|dia|pvc|upvc|ppr|hdpe|copper|gi\b|galvanised|cast iron|clay|concrete|vitreous|type|class)", low))
    a["size_or_rating"] = bool(re.search(r"(\d+[\s-]*(?:mm2|mm²|a\b|amp|kva|kw|v\b|w\b|way|pole|core|gang|ip\d{2})|\b\d+\s*mm|\bsq\.?\s*mm|\btype\b|twin|single|double|\d+\s*x\s*\d+)", low))
    a["compaction_or_thickness"] = bool(re.search(r"(compact\w*|layers?|\d+\s*mm|thick|rammed|consolidat|\bin 150|\bin 200)", low))
    return a


def assess(effective: str, own: str, parent: str, work_type: str, wt_conf: float, unit: str = "",
           is_allowance: bool = False, is_ditto: bool = False, has_data: bool = True):
    """Return dict(severity, label, missing, explanation, check, key) or None when adequate."""
    if is_ditto: return None
    text = effective.strip()
    low = text.lower()
    if not text:
        return {"severity": "High", "label": "No description", "missing": ["description"],
                "explanation": "The row carries quantities or amounts but has no description, so a contractor cannot identify the work being priced.",
                "check": "Insert the full item description (or Ditto with a valid description above) before issuing the BOQ."}
    # -- allowances: need a subject, not full specification
    if is_allowance or ALLOWANCE_RE.search(own):
        subject = STRIP_ALLOW_RE.sub(" ", own).split()
        if len([w for w in subject if len(w) > 3]) < 1:
            return {"severity": "Medium", "label": "Allowance without a stated subject", "missing": ["subject of allowance"],
                    "explanation": "This provisional sum / prime cost / lump-sum allowance does not say which work, supply or service it covers.",
                    "check": "State what the allowance is for (for example 'Provisional sum for landscaping to main entrance') so bidders and the employer understand its scope."}
        return None
    words = len(own.split())
    placeholders = PLACEHOLDER_RE.findall(own)
    out_missing = []
    a = _attrs(text, work_type)
    own_a = _attrs(own, work_type)
    if wt_conf >= 0.35 and work_type in REQUIRED:
        req = list(REQUIRED[work_type])
        if work_type == "CONCRETE" and re.search(r"\b(blinding|screed|surface bed|bed)\b", low):
            req.append("thickness")
        if work_type == "EXCAVATION" and re.search(r"\b(cart\w* away|disposal|dispos\w+)\b", low): req = []
        if work_type == "EXCAVATION" and re.search(r"\b(topsoil|strip\w*|site clearance|clear\w*|trimming|working space|risk of collapse)\b", low): req = []
        for k in req:
            if not a.get(k) and not (a["referenced"] and k not in ("thickness",)):
                out_missing.append(k)
    # general contractor-pricing sanity (independent of trade)
    if words <= 2 and not parent and work_type in ("GENERAL",) and not a["spec"] and not a["dimension"]:
        out_missing.append("scope and specification")
    if placeholders and words < 8:
        return {"severity": "Medium", "label": "Vague or placeholder wording", "missing": ["precise scope"],
                "explanation": f"The description uses open-ended wording ({', '.join(sorted({p.lower() for p in placeholders}))}) without enough detail for a contractor to define the work and its limits.",
                "check": "Replace open-ended wording with the actual work and the materials or quantities it covers, or convert it to a properly described provisional sum."}
    if not out_missing: return None
    uniq = list(dict.fromkeys(out_missing))
    need = ", ".join(NICE.get(k, k) for k in uniq)
    sev = "Medium" if any(k in ("grade_or_mix", "grade_or_size", "unit_type", "system", "depth_or_level", "scope and specification", "material") for k in uniq) else "Low"
    ctx = f" (read together with its parent heading: \u201c{parent[:140]}\u201d)" if parent else ""
    return {"severity": sev, "label": "Description lacks information a contractor needs", "missing": uniq,
            "explanation": f"For {work_type.replace('_', ' ').lower()} work the description{ctx} does not appear to state {need}. Without it a contractor must assume the specification when building the rate.",
            "check": f"Add {need} to the item (or to its parent heading, if it applies to all items beneath), or reference the specification clause or drawing that defines it."}
