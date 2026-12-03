"""Start the optional native project review window."""

import argparse
from math import isfinite
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", type=Path, help="Optional project JSON to open")
    parser.add_argument("--max-step", type=float, default=2.0, help="Maximum station step in meters")
    args = parser.parse_args(argv)
    if not isfinite(args.max_step) or args.max_step <= 0:
        parser.error("--max-step must be positive and finite")
    try:
        from PySide6.QtWidgets import QApplication

        from .desktop_window import ReviewWindow
    except ImportError as exc:
        parser.exit(2, f'Cannot load desktop dependencies: {exc}\nInstall with pip install ".[desktop]"\n')

    app = QApplication([])
    app.setApplicationName("Rail Tunnel Modeler")
    window = ReviewWindow(max_step=args.max_step)
    window.show()
    if args.project is not None:
        window.open_project(args.project)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
