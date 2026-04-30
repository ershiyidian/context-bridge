from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if SRC.exists():
    sys.path.insert(0, str(SRC))

from context_bridge.cli import main


if __name__ == "__main__":
    raise SystemExit(main())
