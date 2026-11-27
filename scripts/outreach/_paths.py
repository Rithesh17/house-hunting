"""Put every scripts/<group>/ folder on sys.path so modules import flat (import db)."""
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1]
for _d in sorted(p for p in _SCRIPTS.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
