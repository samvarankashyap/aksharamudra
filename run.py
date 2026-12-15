"""Start the Akshara Mudra web application.

    python run.py                       # http://127.0.0.1:5000/, opens chivari_adugu.md
    python run.py --port 5050
    python run.py --manuscript my_book.md

This is the same as ``python -m aksharamudra serve`` with the sample story
of this repository preselected.
"""

from __future__ import annotations

import sys
from pathlib import Path

from aksharamudra.cli import main

#: The story this project was built around; shown when the app starts.
SAMPLE = Path(__file__).resolve().parent / "chivari_adugu.md"

if __name__ == "__main__":
    arguments = ["serve", *sys.argv[1:]]
    if "--manuscript" not in sys.argv and SAMPLE.exists():
        arguments += ["--manuscript", str(SAMPLE)]
    sys.exit(main(arguments))
