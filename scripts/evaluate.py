"""Run the same evaluation as ``python -m examgen eval``."""

import sys
from pathlib import Path


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from examgen.__main__ import main

    raise SystemExit(main(["eval", *sys.argv[1:]]))
