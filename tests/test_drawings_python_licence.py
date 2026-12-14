import json, time
from pathlib import Path
import pytest
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization as S
from app.core import licensing as L, pycompat as P
from app.core.drawings import analyse_drawing, compare_with_boq
from app.core.audit import run_audit
from tests.helpers import book

# ------------------------------------------------------------------ drawings
def make_dxf(path, texts):
    lines = ["0", "SECTION", "2", "ENTITIES"]
    for t in texts: lines += ["0", "TEXT", "1", t]
    lines += ["0", "ENDSEC", "0", "EOF"]; Path(path).write_text("\n".join(lines))

def test_drawing_labels_and_missing_boq_items(tmp_path):
    d = tmp_path / "A-101.dxf"; make_dxf(d, ["BUILDING A", "GROUND FLOOR PLAN", "DRAWING A-101", "METALLIC DOOR D1", "ALUMINIUM WINDOW W1", "COLUMN C1"])
    info = analyse_drawing(d); assert info["level"] == "Ground" and "Metal door" in info["elements"] and "Aluminium window" in info["elements"] and info["reference"] == "A-101"
    p = book(tmp_path / "b.xlsx", [("Reinforced concrete C25/30 to columns", "m3", 5, 100, "calc"), ("Steel door 900x2100mm, painted", "no", 4, 100, "calc")], sheet="Ground Floor")
    r = run_audit(p, drawings=[d]); t = [f["title"] for f in r["findings"] if f["category"] == "Missing Items"]
    assert any("Aluminium window" in x for x in t) and not any("Metal door" in x for x in t)      # terminology difference handled

def test_scanned_or_image_drawing_reported_not_guessed(tmp_path):
    from PIL import Image
    p = tmp_path / "plan.png"; Image.new("RGB", (50, 50), "white").save(p); info = analyse_drawing(p)
    assert "OCR" in info["problem"] and not info["elements"]

# ------------------------------------------------------------------ python selection
LISTING = " -V:3.15t         C:\\Python315t\\python.exe\n -V:3.15 *        C:\\Python315\\python.exe\n -V:3.12          C:\\Python312\\python.exe\n"
def test_python_detection_and_selection():
    c = P.parse_py_launcher_list(LISTING); assert [x["version"] for x in c] == [(3, 15), (3, 15), (3, 12)] and c[0]["free_threaded"]
    assert P.select_interpreter(c)["path"].endswith("Python312\\python.exe")           # never the default 3.15
def test_no_supported_python_gives_useful_error():
    c = P.parse_py_launcher_list(" -V:3.15 *  C:\\Python315\\python.exe\n"); assert P.select_interpreter(c) is None
    assert "Python 3.12" in P.describe_failure(c) and "3.15" in P.describe_failure(c)
def test_venv_created_with_selected_interpreter(tmp_path):
    import subprocess, sys
    if sys.version_info[:2] != (3, 12): pytest.skip("needs the tested interpreter")
    subprocess.run([sys.executable, "-m", "venv", str(tmp_path / "v")], check=True)
    exe = tmp_path / "v" / "bin" / "python"; assert P.verify_interpreter(str(exe))

# ------------------------------------------------------------------ licensing
@pytest.fixture
def keys():
    k = ed25519.Ed25519PrivateKey.generate(); return k, k.public_key().public_bytes(S.Encoding.Raw, S.PublicFormat.Raw).hex()
def mk(tmp_path, keys, now, expires="2028-01-01T00:00:00Z", online=True, grace=14 * 86400, issued="2026-01-01T00:00:00Z"):
    k, pub = keys; (tmp_path / "lic.json").write_text(json.dumps(L.sign_doc({"product": "SCOPE", "issued": issued, "expires": expires}, k)))
    clock = {"t": now}
    def fetch(nonce):
        if not state["online"]: raise OSError("offline")
        return L.sign_doc({"time": clock["t"], "nonce": nonce}, k)
    state = {"online": online}
    m = L.LicenceManager(tmp_path / "lic.json", tmp_path / "state.json", pub, fetch, clock=lambda: clock["t"], grace=grace)
    return m, clock, state
T = lambda s: L.parse_ts(s)

def test_expiry_date_enforced_with_trusted_time(tmp_path, keys):
    m, clock, _ = mk(tmp_path, keys, T("2027-12-31T23:59:00Z")); assert m.check().allowed
    clock["t"] = T("2028-01-01T00:00:01Z"); s = m.check(); assert not s.allowed and s.code == L.EXPIRED and "updated authorised version" in s.message
def test_local_clock_cannot_extend_expiry_when_online(tmp_path, keys):
    k, pub = keys; (tmp_path / "lic.json").write_text(json.dumps(L.sign_doc({"product": "SCOPE", "issued": "2026-01-01T00:00:00Z", "expires": "2028-01-01T00:00:00Z"}, k)))
    m = L.LicenceManager(tmp_path / "lic.json", tmp_path / "s.json", pub, lambda n: L.sign_doc({"time": T("2028-06-01T00:00:00Z"), "nonce": n}, k), clock=lambda: T("2026-12-07T00:00:00Z"))
    assert m.check().code == L.EXPIRED                        # server time wins over a wound-back PC clock
def test_tampered_licence_rejected(tmp_path, keys):
    m, _, _ = mk(tmp_path, keys, T("2027-01-01T00:00:00Z")); d = json.loads((tmp_path / "lic.json").read_text()); d["expires"] = "2099-01-01T00:00:00Z"; (tmp_path / "lic.json").write_text(json.dumps(d))
    assert m.check().code == L.INVALID
def test_replayed_or_forged_time_ignored(tmp_path, keys):
    k, pub = keys; other = ed25519.Ed25519PrivateKey.generate()
    (tmp_path / "lic.json").write_text(json.dumps(L.sign_doc({"product": "SCOPE", "issued": "2026-01-01T00:00:00Z", "expires": "2028-01-01T00:00:00Z"}, k)))
    forged = L.LicenceManager(tmp_path / "lic.json", tmp_path / "s.json", pub, lambda n: L.sign_doc({"time": 1.0, "nonce": n}, other), clock=lambda: T("2027-01-01T00:00:00Z"))
    assert forged._online_time() is None
    replay = L.LicenceManager(tmp_path / "lic.json", tmp_path / "s2.json", pub, lambda n: L.sign_doc({"time": 1.0, "nonce": "old"}, k), clock=lambda: T("2027-01-01T00:00:00Z"))
    assert replay._online_time() is None
def test_temporary_offline_within_grace_allowed(tmp_path, keys):
    m, clock, st = mk(tmp_path, keys, T("2027-06-01T00:00:00Z")); assert m.check().code == L.OK
    st["online"] = False; clock["t"] += 5 * 86400; s = m.check(); assert s.allowed and s.code == L.OK_GRACE
def test_offline_beyond_grace_requires_verification(tmp_path, keys):
    m, clock, st = mk(tmp_path, keys, T("2027-06-01T00:00:00Z")); m.check(); st["online"] = False; clock["t"] += 15 * 86400
    s = m.check(); assert not s.allowed and s.code == L.VERIFY
def test_offline_cannot_run_past_expiry_even_within_grace(tmp_path, keys):
    m, clock, st = mk(tmp_path, keys, T("2027-12-30T00:00:00Z")); m.check(); st["online"] = False; clock["t"] += 3 * 86400
    assert m.check().code == L.EXPIRED
def test_clock_rollback_detected(tmp_path, keys):
    m, clock, st = mk(tmp_path, keys, T("2027-06-01T00:00:00Z")); m.check(); st["online"] = False; clock["t"] += 2 * 86400; assert m.check().allowed
    clock["t"] -= 5 * 86400; s = m.check(); assert not s.allowed and s.code == L.ROLLBACK
def test_first_run_offline_gets_limited_grace(tmp_path, keys):
    m, clock, st = mk(tmp_path, keys, T("2027-06-01T00:00:00Z"), online=False); assert m.check().code == L.OK_GRACE
    clock["t"] += 15 * 86400; assert m.check().code == L.VERIFY
def test_tampered_cache_is_ignored(tmp_path, keys):
    m, clock, st = mk(tmp_path, keys, T("2027-06-01T00:00:00Z")); m.check(); st["online"] = False
    d = json.loads((tmp_path / "state.json").read_text()); d["server_time"] = T("2026-01-01T00:00:00Z"); (tmp_path / "state.json").write_text(json.dumps(d))
    assert m._load() is None
def test_shipped_licence_expires_2028_01_01():
    root = Path(__file__).resolve().parents[1]; d = json.loads((root / "scope_licence.json").read_text())
    assert L.verify_signed(d) and d["expires"] == "2028-01-01T00:00:00Z"
def test_expiry_not_shown_in_ui_source():
    root = Path(__file__).resolve().parents[1]; assert "2028" not in (root / "app" / "ui" / "main_window.py").read_text()
