import sys
import types
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

mod = types.ModuleType("fiyat_alarm_botu")
mod.__path__ = [str(root_dir)]
sys.modules["fiyat_alarm_botu"] = mod
