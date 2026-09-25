"""Exercise bundled dependencies in isolated temporary storage before distribution."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile


def main(argv=None):
    parser = argparse.ArgumentParser(description="Verify a packaged application")
    parser.add_argument("result", type=Path)
    args = parser.parse_args(argv)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    import pandas as pd
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from facility_rating_app.cli import main as cli
    from facility_rating_app.gui.app import main as desktop

    with tempfile.TemporaryDirectory(prefix="facility-rating-smoke-") as directory:
        root = Path(directory)
        database = root / "smoke.sqlite3"
        if cli(["--db", str(database), "--seed-demo", "--calculate", "1"]) != 0:
            raise RuntimeError("Packaged seed/calculation failed")
        with closing(sqlite3.connect(database)) as connection:
            if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("Packaged database integrity check failed")
        workbook = root / "roundtrip.xlsx"
        pd.DataFrame({"rating": [624]}).to_excel(workbook, index=False, engine="openpyxl")
        if pd.read_excel(workbook, engine="openpyxl").iloc[0, 0] != 624:
            raise RuntimeError("Packaged Excel round trip failed")
        application = QApplication.instance() or QApplication([])
        QTimer.singleShot(500, application.quit)
        try:
            if desktop(["--db", str(database)]) != 0:
                raise RuntimeError("Packaged desktop launch failed")
        finally:
            for window in application.topLevelWidgets():
                window.close()
            # Release the log file before temporary-directory removal on Windows.
            import logging
            for handler in list(logging.getLogger().handlers):
                if getattr(handler, "_facility_log", False):
                    logging.getLogger().removeHandler(handler)
                    handler.close()
    args.result.write_text("ok\n", encoding="utf-8")
    return 0
