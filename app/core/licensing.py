"""SCOPE licensing: signed licence + signed trusted time + clock-rollback protection.

Only this module talks to a server (time verification); BOQ data never leaves the machine.
* The expiry lives inside a signed licence file (Ed25519), not in a visible UI field or editable setting.
* Trusted time comes from a licensing/time service that signs {time, nonce}; replayed responses are rejected.
* Verified time is cached (HMAC-protected). Offline use is allowed for a limited grace period (default 14 days)
  measured from the last successful verification; clock roll-back forces re-verification.
* The developer can issue a new signed licence with a different expiry in any future release.
"""
from __future__ import annotations
import base64, hashlib, hmac, json, os, platform, time, uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.exceptions import InvalidSignature
from .licensing_keys import PUBLIC_KEY_HEX

PRODUCT = "SCOPE"
GRACE_SECONDS = 14 * 86400
ROLLBACK_TOLERANCE = 300           # seconds of clock jitter tolerated
DEFAULT_TIME_URL = os.environ.get("SCOPE_TIME_URL", "https://licence.example.invalid/api/time")

OK, OK_GRACE, EXPIRED, VERIFY, INVALID, ROLLBACK = "OK", "OK_OFFLINE_GRACE", "EXPIRED", "VERIFICATION_REQUIRED", "INVALID_LICENCE", "CLOCK_ROLLBACK"

@dataclass
class Status:
    code: str
    allowed: bool
    message: str

def _canon(d: dict) -> bytes:
    return json.dumps(d, sort_keys=True, separators=(",", ":")).encode()

def _pub(pub_hex=None):
    return ed25519.Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex or PUBLIC_KEY_HEX))

def verify_signed(doc: dict, pub_hex=None) -> bool:
    try:
        sig = base64.b64decode(doc["sig"]); body = {k: v for k, v in doc.items() if k != "sig"}
        _pub(pub_hex).verify(sig, _canon(body)); return True
    except (KeyError, ValueError, InvalidSignature, TypeError):
        return False

def sign_doc(body: dict, private_key) -> dict:
    return {**body, "sig": base64.b64encode(private_key.sign(_canon(body))).decode()}

def parse_ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()

def machine_secret() -> bytes:
    return hashlib.sha256(f"{uuid.getnode()}|{platform.node()}|SCOPE-cache".encode()).digest()

class LicenceManager:
    def __init__(self, licence_path, state_path, pub_hex=None, time_fetcher=None, clock=time.time, grace=GRACE_SECONDS):
        self.licence_path, self.state_path = Path(licence_path), Path(state_path)
        self.pub_hex, self.fetch, self.clock, self.grace = pub_hex, time_fetcher, clock, grace

    # ---- cache (HMAC-protected; tampering is treated as no cache)
    def _load(self):
        try:
            d = json.loads(self.state_path.read_text()); mac = d.pop("mac")
            if hmac.compare_digest(mac, hmac.new(machine_secret(), _canon(d), "sha256").hexdigest()): return d
        except Exception: pass
        return None
    def _save(self, d):
        d = dict(d); d["mac"] = hmac.new(machine_secret(), _canon({k: v for k, v in d.items() if k != "mac"}), "sha256").hexdigest()
        self.state_path.parent.mkdir(parents=True, exist_ok=True); self.state_path.write_text(json.dumps(d))

    def _licence(self):
        try: doc = json.loads(Path(self.licence_path).read_text())
        except Exception: return None
        if not verify_signed(doc, self.pub_hex) or doc.get("product") != PRODUCT: return None
        return doc

    def _online_time(self):
        """Return verified server epoch or None (offline / bad signature / replay)."""
        if not self.fetch: return None
        nonce = uuid.uuid4().hex
        try: resp = self.fetch(nonce)
        except Exception: return None
        if not isinstance(resp, dict) or resp.get("nonce") != nonce or not verify_signed(resp, self.pub_hex): return None
        try: return float(resp["time"])
        except Exception: return None

    def check(self) -> Status:
        lic = self._licence()
        if lic is None: return Status(INVALID, False, "This copy of SCOPE does not have a valid licence file. Please obtain an authorised version.")
        expiry = parse_ts(lic["expires"]); now_local = self.clock(); st = self._load() or {}
        server_now = self._online_time()
        if server_now is not None:
            self._save({"server_time": server_now, "local_at_fetch": now_local, "last_local_seen": now_local, "verified_at_server": server_now})
            return self._decide(server_now, expiry, OK, "Licence verified.")
        # ---- offline path
        if st:
            last_seen = st.get("last_local_seen", 0)
            if now_local < last_seen - ROLLBACK_TOLERANCE:
                return Status(ROLLBACK, False, "The computer clock appears to have been set back. Connect to the internet so SCOPE can verify the time.")
            elapsed = now_local - st["local_at_fetch"]
            if elapsed < -ROLLBACK_TOLERANCE: return Status(ROLLBACK, False, "The computer clock appears to have been set back. Connect to the internet so SCOPE can verify the time.")
            est_now = st["server_time"] + max(elapsed, 0)
            self._save({**st, "last_local_seen": max(now_local, last_seen)})
            if est_now - st["verified_at_server"] > self.grace:
                return Status(VERIFY, False, "SCOPE needs to verify your licence online. Please connect to the internet and restart.")
            return self._decide(est_now, expiry, OK_GRACE, "Running offline (limited grace period).")
        # first run, never verified: allow a one-off grace period if the local clock is plausible
        issued = parse_ts(lic.get("issued", "1970-01-01T00:00:00Z"))
        if now_local < issued - ROLLBACK_TOLERANCE: return Status(ROLLBACK, False, "The computer clock is earlier than the licence issue date. Connect to the internet to verify the time.")
        first = st.get("first_offline", now_local)
        self._save({"first_offline": first, "last_local_seen": now_local, "server_time": now_local, "local_at_fetch": now_local, "verified_at_server": now_local - self.grace * 0})
        if now_local - first > self.grace: return Status(VERIFY, False, "SCOPE needs to verify your licence online. Please connect to the internet and restart.")
        return self._decide(now_local, expiry, OK_GRACE, "First run offline (limited grace period).")

    def _decide(self, now, expiry, ok_code, msg):
        if now >= expiry:
            return Status(EXPIRED, False, "This tester version of SCOPE is no longer valid. An updated authorised version is required to continue. Please contact your SCOPE provider.")
        return Status(ok_code, True, msg)

def http_time_fetcher(url=DEFAULT_TIME_URL, timeout=4):
    import urllib.request
    def fetch(nonce):
        with urllib.request.urlopen(f"{url}?nonce={nonce}", timeout=timeout) as r: return json.loads(r.read().decode())
    return fetch
