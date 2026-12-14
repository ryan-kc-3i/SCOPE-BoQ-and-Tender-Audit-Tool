import os, sys
from pathlib import Path
def resource_root() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
def user_data_dir() -> Path:
    base = os.environ.get("SCOPE_DATA_DIR") or (Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "SCOPE")
    p = Path(base); p.mkdir(parents=True, exist_ok=True); return p
