"""Frozen M2 configuration shared by all pipeline steps (configs/frozen.json)."""

import json
from pathlib import Path

CONFIG = json.loads((Path(__file__).resolve().parent.parent / "configs" / "frozen.json").read_text(encoding="utf-8"))
