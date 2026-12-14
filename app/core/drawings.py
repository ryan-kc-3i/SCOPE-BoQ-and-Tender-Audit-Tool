"""Drawing-to-BOQ checking — TEXT/LABEL level only.

Reads the text layer of PDF drawings and TEXT/MTEXT entities of ASCII DXF files. It extracts title-block
style information (drawing type, building, level, reference) and labelled elements/materials.
It does NOT perform geometric take-off or measurement, and cannot read scanned/raster drawings
(no OCR in this release); such files are reported as unreadable. Uncertain matches are human-review.
"""
from __future__ import annotations
import re
from pathlib import Path

ELEMENT_VOCAB = {
    "Metal door": [r"metal(?:lic)? doors?", r"steel doors?", r"\bmd\d*\b"],
    "Timber door": [r"timber doors?", r"wood(?:en)? doors?", r"flush doors?", r"\btd\d*\b"],
    "Aluminium window": [r"alumin(?:i)?um windows?", r"\balu\.? windows?", r"\baw\d*\b"],
    "Steel window": [r"steel windows?", r"metal windows?"],
    "Column": [r"\bcolumns?\b", r"\bcol\.? ?\w?\d+"],
    "Beam": [r"\bbeams?\b"],
    "Slab": [r"\bslabs?\b"],
    "Staircase": [r"\bstair(?:case)?s?\b"],
    "Roof covering": [r"roof(?:ing)? (?:sheets?|tiles?|covering)", r"iron sheets?", r"\bppgi\b"],
    "Ceiling": [r"\bceiling\b", r"gypsum", r"suspended ceiling"],
    "Floor tiles": [r"floor tiles?", r"ceramic tiles?", r"porcelain", r"\bterrazzo\b"],
    "Wall tiles": [r"wall tiles?"],
    "Paint": [r"\bpaint\w*", r"\bemulsion\b"],
    "Sanitary fittings": [r"\bwc\b", r"wash hand basin|\bwhb\b", r"\burinal\b"],
    "Balustrade": [r"balustrade", r"handrail"],
    "Rainwater goods": [r"gutter", r"downpipe", r"rain ?water pipe"],
}
BOQ_SYNONYMS = {
    "Metal door": [r"metal(?:lic)? door", r"steel door", r"door.*(?:steel|metal)"],
    "Timber door": [r"timber door", r"wood\w* door", r"flush door", r"door.*timber"],
    "Aluminium window": [r"alumin\w+ window", r"window.*alumin\w+", r"alu\w* window"],
    "Steel window": [r"steel window", r"metal window", r"window.*steel"],
    "Column": [r"column"], "Beam": [r"beam"], "Slab": [r"slab"], "Staircase": [r"stair"],
    "Roof covering": [r"roof", r"iron sheet", r"ppgi"], "Ceiling": [r"ceiling", r"gypsum"],
    "Floor tiles": [r"floor tile", r"tiling", r"terrazzo", r"ceramic", r"porcelain"], "Wall tiles": [r"wall tile", r"tiling to wall"],
    "Paint": [r"paint", r"emulsion"], "Sanitary fittings": [r"\bwc\b", r"basin", r"urinal", r"sanitary"],
    "Balustrade": [r"balustrade", r"handrail"], "Rainwater goods": [r"gutter", r"downpipe", r"rain ?water"],
}
LEVEL_RE = re.compile(r"\b(basement|ground|first|second|third|fourth|fifth|roof|mezzanine|typical|upper|\d+(?:st|nd|rd|th))[\s-]*(?:floor|level)?\s*(?:plan|layout|slab)?", re.I)
DTYPE_RE = re.compile(r"\b(floor plan|site plan|roof plan|elevations?|sections?|door schedule|window schedule|finishes schedule|foundation plan|structural plan|reflected ceiling plan|plan)\b", re.I)
BUILDING_RE = re.compile(r"\b(?:building|block|house|villa|tower|wing)\s*[-:]?\s*([A-Z0-9]{1,3}|[A-Z][a-z]+)\b")
REF_RE = re.compile(r"\b([A-Z]{1,4}[-/ ]?\d{2,4}[A-Z]?)\b")

def read_drawing_text(path):
    p = Path(path); ext = p.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        r = PdfReader(str(p)); txt = "\n".join((pg.extract_text() or "") for pg in r.pages)
        if not txt.strip():
            return "", "No selectable text. This looks like a raster/scanned drawing; OCR is not included in this release."
        return txt, ""
    if ext == ".dxf":
        lines = p.read_text(errors="ignore").splitlines(); out = []; i = 0
        while i + 1 < len(lines):
            code, val = lines[i].strip(), lines[i + 1]
            if code in ("1", "3") and val.strip(): out.append(re.sub(r"\\[A-Za-z0-9.;]+|[{}]", " ", val).replace("\\P", " ").strip())
            i += 2
        return "\n".join(out), "" if out else "No TEXT/MTEXT entities found in the DXF."
    if ext in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}:
        return "", "Image drawings need OCR, which is not included in this release. Export the drawing as a text-based PDF or DXF."
    return "", f"Unsupported drawing type {ext}."

def analyse_drawing(path):
    text, problem = read_drawing_text(path)
    info = {"file": Path(path).name, "problem": problem, "drawing_type": "", "building": "", "level": "", "reference": "", "elements": {}}
    if not text: return info
    up = text
    m = DTYPE_RE.search(up); info["drawing_type"] = m.group(1).title() if m else ""
    m = LEVEL_RE.search(up); info["level"] = (m.group(1).title() if m else "")
    m = BUILDING_RE.search(up); info["building"] = (m.group(0).title() if m else "")
    refs = [x for x in REF_RE.findall(up) if re.search(r"[A-Z]", x) and re.search(r"\d", x)]
    info["reference"] = refs[0] if refs else ""
    low = text.lower()
    for name, pats in ELEMENT_VOCAB.items():
        hits = sum(len(re.findall(p, low)) for p in pats)
        if hits: info["elements"][name] = hits
    return info

def _level_matches(level: str, sheet: str) -> bool:
    if not level: return True
    s = sheet.lower(); l = level.lower()
    return l in s or (l.startswith(("1", "first")) and "first" in s) or (l.startswith(("2", "second")) and "second" in s)

def compare_with_boq(drawings, rows):
    """Return missing-item candidates: drawing labels without any corresponding BOQ item."""
    items = [r for r in rows if r.get("kind") == "item"]
    out = []
    for d in drawings:
        if d["problem"] or not d["elements"]: continue
        for el in d["elements"]:
            pats = [re.compile(p, re.I) for p in BOQ_SYNONYMS.get(el, [])]
            hit_any = [r for r in items if any(p.search(r.get("effective_description") or r["description"]) for p in pats)]
            if not hit_any:
                out.append({"drawing": d, "element": el, "kind": "absent", "sheet": ""})
            elif d["level"] and not any(_level_matches(d["level"], r["sheet"]) for r in hit_any) and len({r['sheet'] for r in items}) > 1:
                out.append({"drawing": d, "element": el, "kind": "other_level", "sheet": hit_any[0]["sheet"]})
    return out
