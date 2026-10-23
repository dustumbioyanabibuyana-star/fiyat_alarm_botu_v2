"""
Package entry point for running via:
  python -m fiyat_alarm_botu
"""

import sys
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from fiyat_alarm_botu.main import main

if __name__ == "__main__":
    main()
