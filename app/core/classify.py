"""Context-aware work-type classification.

Order of evidence: (1) the activity (action verb / implied-action noun) in the item's own
description, (2) material/product words in the own description, (3) parent description,
(4) section heading, (5) unit. Element words (columns, foundations, beams...) NEVER decide the
trade on their own: "Excavate for column bases" is EXCAVATION, not CONCRETE.
Returns (work_type, confidence 0-1, reasons). Low confidence => type-specific rules are skipped.
"""
from __future__ import annotations
import re

# strong activity cues: (regex, work type, weight)
ACTION_CUES = [
    (r"\b(excavat\w*|dig(?:ging)?|trench(?:es|ing)?\s+excavat\w*|cart(?:ing)?\s+away|dispos\w+ of (?:excavated|surplus)|strip(?:ping)?\s+(?:top)?soil|topsoil|site clearance|trimming)\b", "EXCAVATION", 6),
    (r"\b(sand blinding|blinding sand|blinding with sand)\b", "FILLING", 8),
    (r"\bblinding\b", "CONCRETE", 4),
    (r"\b(?:steel |mm )?bars?\b", "REINFORCEMENT", 4),
    (r"\b(backfill\w*|filling|hardcore|murram|compact\w*|blinding sand|imported fill|selected fill|fill(?:ed)? (?:with|to)|return(?:ing)? fill)\b", "FILLING", 5),
    (r"\b(formwork|shuttering|falsework|soffit forms?)\b", "FORMWORK", 7),
    (r"\b(reinforcement|reinforcing|rebar|bar reinforcement|high yield|mild steel bars?|brc|fabric reinforcement|mesh reinforcement|y\d{1,2}\b|r\d{1,2}\b bars?|bs ?4449)\b", "REINFORCEMENT", 7),
    (r"\b(damp[\s-]?proof(?:ing)?|dpc|dpm|waterproof\w*|bituminous|tanking|membrane)\b", "WATERPROOFING", 6),
    (r"\b(blockwork|brickwork|block walling|brick walling|stonework|masonry|walling in|hollow blocks?|solid blocks?|bricks?)\b", "MASONRY", 5),
    (r"\b(roofing|roof covering|roof sheets?|roof tiles?|ridge cap|flashing|gutters?|fascia|rainwater)\b", "ROOFING", 5),
    (r"\b(plaster\w*|render\w*|screed\w*|pointing)\b", "PLASTERING", 5),
    (r"\b(paint\w*|emulsion|varnish\w*|distemper|enamel|primer|undercoat|skim coat)\b", "PAINTING", 5),
    (r"\b(floor tiles?|wall tiles?|tiling|ceramic|porcelain|terrazzo|granite|marble|vinyl|laminate flooring)\b", "FLOOR_WALL_FINISH", 5),
    (r"\b(ceiling|suspended ceiling|gypsum board|plasterboard|false ceiling)\b", "CEILING", 5),
    (r"\b(doors?|door frames?|ironmongery|shutters?|door sets?)\b", "DOORS", 5),
    (r"\b(windows?|glazing|glass|curtain wall|louvers?|louvres?)\b", "WINDOWS", 5),
    (r"\b(steel(?:work)?|structural steel|balustrade|handrail|metalwork|purlins?|trusses|fabricated steel)\b", "METALWORK", 4),
    (r"\b(timber|carpentry|joinery|wardrobe|cupboard|kitchen units?)\b", "JOINERY", 4),
    (r"\b(wc|water closets?|wash hand basins?|basins?|urinals?|sinks?|taps?|showers?|sanitary|pipes?|piping|valves?|water tanks?|plumbing)\b", "PLUMBING", 4),
    (r"\b(cables?|conduits?|sockets?|switch(?:es)?|luminaires?|lighting|distribution boards?|db\b|earthing|trunking|mccb|lamp)\b", "ELECTRICAL", 4),
    (r"\b(manholes?|inspection chambers?|drains?|drainage|septic|soakaway|sewer)\b", "DRAINAGE", 4),
    (r"\b(paving|kerbs?|interlocking|cabro|asphalt|tarmac|landscap\w+)\b", "EXTERNAL_WORKS", 4),
    (r"\b(preliminaries|mobili[sz]ation|site (?:office|establishment)|insurance|temporary works|hoarding|setting out)\b", "PRELIMINARIES", 5),
]
# implied-action nouns: they communicate the activity without a verb
IMPLIED_ACTION = {"blinding", "screed", "screeding", "plastering", "rendering", "pointing", "formwork", "reinforcement", "painting", "tiling", "paving", "waterproofing", "dpc"}
# material words (weak evidence for the *own* description only)
MATERIAL_CUES = [
    (r"\b(concrete|c\d{2}(?:/\d{2})?|grade\s*\d{2}|1\s*:\s*2\s*:\s*4|1\s*:\s*3\s*:\s*6|ready[\s-]?mix|n/mm2|n/mm²|poured|cast in[\s-]?situ|in[\s-]?situ|blinding concrete|mass concrete)\b", "CONCRETE", 5),
]
SECTION_MAP = [
    (r"\bearth\s?works?|excavat|site clearance|bulk excavation", "EXCAVATION"),
    (r"\bfilling|backfill", "FILLING"),
    (r"\bconcrete|in[\s-]?situ|reinforced concrete", "CONCRETE"),
    (r"\bformwork", "FORMWORK"), (r"\breinforcement", "REINFORCEMENT"),
    (r"\bmasonry|blockwork|brickwork|walling", "MASONRY"),
    (r"\bwaterproof|damp.?proof", "WATERPROOFING"), (r"\broof", "ROOFING"),
    (r"\bplaster|render|screed", "PLASTERING"), (r"\bpaint|decorat", "PAINTING"),
    (r"\bfloor\w* finish|wall finish|tiling", "FLOOR_WALL_FINISH"), (r"\bceiling", "CEILING"),
    (r"\bdoor", "DOORS"), (r"\bwindow|glazing", "WINDOWS"), (r"\bmetalwork|steelwork", "METALWORK"),
    (r"\bjoinery|carpentry", "JOINERY"), (r"\bplumbing|sanitary", "PLUMBING"),
    (r"\belectrical|lighting|power", "ELECTRICAL"), (r"\bdrainage", "DRAINAGE"),
    (r"\bexternal works?|paving|landscap", "EXTERNAL_WORKS"), (r"\bpreliminar", "PRELIMINARIES"),
]
UNIT_HINT = {"m3": {"EXCAVATION": 1, "CONCRETE": 1, "FILLING": 1}, "kg": {"REINFORCEMENT": 2, "METALWORK": 1}, "t": {"REINFORCEMENT": 2}}


def classify_text(text: str, cues=ACTION_CUES, mult=1.0):
    scores = {}; hits = {}
    low = re.sub(r"concrete\s+(block\w*|pav\w+|tiles?|kerbs?|roofing)", r" \1", (text or "").lower())
    for pat, wt, w in cues:
        m = re.search(pat, low)
        if m:
            scores[wt] = scores.get(wt, 0) + w * mult; hits.setdefault(wt, m.group(0))
    return scores, hits


def classify_section(text: str):
    low = (text or "").lower()
    for pat, wt in SECTION_MAP:
        if re.search(pat, low): return wt
    return None


def first_action_type(desc: str):
    """The activity named at the *start* of the description is the strongest evidence."""
    low = (desc or "").lower().strip()
    head = " ".join(low.split()[:4])
    for pat, wt, _ in ACTION_CUES:
        if re.search(pat, head): return wt
    return None


def classify_item(own: str, parent: str = "", section: str = "", unit: str = ""):
    own_l = (own or "").lower()
    scores, hits = classify_text(own, ACTION_CUES, 1.0)
    m_scores, m_hits = classify_text(own, MATERIAL_CUES, 1.0)
    for k, v in m_scores.items(): scores[k] = scores.get(k, 0) + v; hits.setdefault(k, m_hits[k])
    lead = first_action_type(own)
    if lead: scores[lead] = scores.get(lead, 0) + 6; hits.setdefault(lead, "leading activity")
    # "excavat*" anywhere in the own description is decisive: nothing else can make it concrete
    if re.search(r"\bexcavat\w*|\bdig\b|\bcart(?:ing)? away\b", own_l): scores["EXCAVATION"] = scores.get("EXCAVATION", 0) + 8
    if not scores or max(scores.values()) < 4:
        # own description says little (e.g. "Footings"): inherit from parent, then section
        p_scores, p_hits = classify_text(parent, ACTION_CUES, 0.9)
        pm, pmh = classify_text(parent, MATERIAL_CUES, 1.0)
        for k, v in list(p_scores.items()) + list(pm.items()): scores[k] = scores.get(k, 0) + v
        for k, v in {**p_hits, **pmh}.items(): hits.setdefault(k, v + " (parent)")
        sec = classify_section(section)
        if sec: scores[sec] = scores.get(sec, 0) + 2; hits.setdefault(sec, "section heading")
    sec = classify_section(section)
    if sec and sec in scores: scores[sec] += 1
    for wt, w in UNIT_HINT.get((unit or "").lower().replace("³", "3").replace("²", "2"), {}).items():
        if wt in scores: scores[wt] += w
    if not scores: return "GENERAL", 0.0, ["no trade cue"]
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    top, ts = ranked[0]; second = ranked[1][1] if len(ranked) > 1 else 0
    conf = max(0.0, min(1.0, (ts - second) / max(ts, 1) * 0.6 + min(ts, 10) / 10 * 0.4))
    if ts < 3: return "GENERAL", conf * 0.5, [f"weak evidence: {top}"]
    return top, conf, [f"{top}: {hits.get(top, '')}"]


def has_implied_action(desc: str) -> bool:
    low = (desc or "").lower()
    return any(re.search(rf"\b{w}\b", low) for w in IMPLIED_ACTION)
