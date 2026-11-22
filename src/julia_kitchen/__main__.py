"""Entry point: ``python -m julia_kitchen [gui|...]``.

Tanpa argumen -> tampilkan bantuan CLI. Dengan ``gui`` -> buka GUI.
"""

from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
