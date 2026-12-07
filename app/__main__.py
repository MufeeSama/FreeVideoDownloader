"""Entrypoint for ``python -m app``."""

import os
import sys


def run() -> None:
    if "--dev" in sys.argv:
        os.environ.setdefault("FVD_DEV_URL", "http://127.0.0.1:5173")

    from .main import main

    main()


if __name__ == "__main__":
    run()
