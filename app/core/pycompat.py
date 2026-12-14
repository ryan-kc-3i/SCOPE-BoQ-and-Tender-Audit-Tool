"""Python interpreter detection/selection (mirrors scripts/find_python.ps1 so it can be unit-tested).
Supported versions are only those tested against the dependency set (see app/version.py)."""
from __future__ import annotations
import re, subprocess, sys
from ..version import SUPPORTED_PYTHON

LINE = re.compile(r"^\s*-(?:V:)?(?P<ver>\d+\.\d+)(?P<tags>[-\w]*)\s*(?P<star>\*)?\s+(?P<path>.+?)\s*$")

def parse_py_launcher_list(text: str):
    """Parse the output of `py -0p`. Free-threaded builds (tag 't') are kept but flagged unsupported."""
    out = []
    for ln in text.splitlines():
        m = LINE.match(ln)
        if not m: continue
        major, minor = (int(x) for x in m.group("ver").split("."))
        tags = m.group("tags") or ""
        out.append({"version": (major, minor), "path": m.group("path"), "default": bool(m.group("star")), "free_threaded": "t" in tags.replace("-64", "").replace("-32", "")})
    return out

def select_interpreter(candidates, supported=SUPPORTED_PYTHON):
    """Pick the first supported, non-free-threaded interpreter in *preference order of `supported`*.
    The launcher's default (often the newest Python) is deliberately ignored."""
    for want in supported:
        for c in candidates:
            if c["version"] == want and not c["free_threaded"]: return c
    return None

def describe_failure(candidates, supported=SUPPORTED_PYTHON):
    have = ", ".join(f"{c['version'][0]}.{c['version'][1]}{'t' if c['free_threaded'] else ''}" for c in candidates) or "none"
    need = ", ".join(f"{a}.{b}" for a, b in supported)
    return f"No supported Python found. SCOPE source setup needs Python {need} (found: {have}). Install it from python.org; other Python versions are left untouched."

def verify_interpreter(path, supported=SUPPORTED_PYTHON):
    r = subprocess.run([path, "-c", "import sys;print(sys.version_info[0],sys.version_info[1],getattr(sys,'_is_gil_enabled',lambda:True)())"], capture_output=True, text=True, timeout=30)
    if r.returncode != 0: return False
    a, b, gil = r.stdout.split(); return (int(a), int(b)) in supported and gil == "True"

def runtime_ok():
    return sys.version_info[:2] in SUPPORTED_PYTHON
