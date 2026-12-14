"""Completeness (Missing Items).

Baseline-only logic: expected fundamental elements are looked up in the BOQ; extra project-specific
items (e.g. glass balustrades) are never penalised. Discipline-aware: a building checklist is not
applied to an MEP BOQ. The legacy 726-entry master checklist is used only for MANDATORY entries
whose worksheet name matches an actual BOQ sheet, graded LOW and capped to avoid noise.
"""
from __future__ import annotations
import json, re
from pathlib import Path
from difflib import SequenceMatcher
from .importer import norm

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "templates" / "baseline_elements.json"
CHECKLIST = ROOT / "templates" / "combined_master_checklist.json"

def load_baseline():
    return json.loads(BASELINE.read_text(encoding="utf-8"))

def detect_disciplines(corpus: str, data=None):
    data = data or load_baseline()
    scores = {d: sum(len(re.findall(r"\b" + re.escape(k), corpus)) for k in kws) for d, kws in data["discipline_keywords"].items()}
    total = sum(scores.values())
    if total < 3: return [], scores
    return [d for d, s in scores.items() if s / total >= 0.25 and s >= 3], scores

def _has(corpus, words):
    # word-start (prefix) matching: "excavat" matches excavation/excavate, but "roof" never matches "proof"
    return any(re.search(r"\b" + re.escape(w.strip()), corpus) for w in words)

def baseline_missing(rows):
    data = load_baseline()
    items = [r for r in rows if r.get("kind") == "item"]
    corpus = " ".join((r.get("effective_description") or r.get("description", "")).lower() for r in items)
    discs, scores = detect_disciplines(corpus, data)
    out = []
    for d in discs:
        for el in data["disciplines"].get(d, []):
            present = _has(corpus, el["patterns"])
            ctx = _has(corpus, el["when"])
            if ctx and not present:
                out.append({"discipline": d, "element": el, "severity": el["severity"]})
    return out, discs, scores

def checklist_missing(rows, sheet_names, cap=25):
    if not CHECKLIST.exists(): return []
    entries = json.loads(CHECKLIST.read_text(encoding="utf-8"))
    sheet_map = {}
    for s in sheet_names:
        for e in {x.get("worksheet", "") for x in entries}:
            if e and (norm(e) in norm(s) or norm(s) in norm(e)) and len(norm(s)) > 3: sheet_map.setdefault(s, e)
    out = []
    for sheet, ws in sheet_map.items():
        cands = [r for r in rows if r.get("sheet") == sheet and r.get("kind") == "item"]
        if len(cands) < 3: continue
        texts = [norm(r.get("effective_description") or r["description"]) for r in cands]
        found = []
        for e in entries:
            if e.get("worksheet") != ws or e.get("applicability") != "Mandatory": continue
            exp = norm(e["description"])
            toks = {t for t in exp.split() if len(t) > 3 and t not in {"supply", "install", "provide", "including", "complete", "works", "all", "with", "from", "and"}}
            best = 0.0
            for t in texts:
                ct = set(t.split()); rec = len(toks & ct) / len(toks) if toks else 0
                best = max(best, SequenceMatcher(None, exp, t).ratio(), 0.85 * rec)
            if best < 0.5: found.append(e)
        for e in found[:cap]: out.append({"sheet": sheet, "entry": e})
        if len(found) > cap: out.append({"sheet": sheet, "entry": None, "overflow": len(found) - cap})
    return out
