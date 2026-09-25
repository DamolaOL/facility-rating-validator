"""Exercise the runnable Phase 1 boundary without touching a user's database."""
from pathlib import Path
import subprocess
import sys

from facility_rating_app.cli import main


def test_cli_demo_and_repeat_seed(tmp_path, capsys) -> None:
    path = str(tmp_path / "demo.sqlite3")
    assert main(["--db", path, "--seed-demo", "--calculate", "1"]) == 0
    output = capsys.readouterr().out
    assert output.count("°F /") == 152
    assert "DEMO / NON-ENGINEERING DATA" in output
    assert main(["--db", path, "--seed-demo"]) == 0
    assert "seed skipped" in capsys.readouterr().out


def test_cli_unknown_facility_returns_failure(tmp_path, capsys) -> None:
    assert main(["--db", str(tmp_path / "empty.sqlite3"), "--calculate", "1"]) == 1
    assert "Unable to complete" in capsys.readouterr().out


def test_engine_import_and_use_without_site_packages() -> None:
    # -S removes third-party packages; this proves the engine has no ORM/Qt dependency.
    root = Path(__file__).resolve().parents[1]
    completed = subprocess.run([sys.executable, "-S", "-c",
        "from facility_rating_app.services.rating_engine import RatingEngine; "
        "assert len(RatingEngine().temperatures) == 38"],
        cwd=root, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


def test_script_accepts_equals_style_calculate_option(tmp_path):
    root = Path(__file__).resolve().parents[1]
    database = tmp_path / "equals.sqlite3"
    assert main(["--db", str(database), "--seed-demo"]) == 0
    result = subprocess.run([sys.executable, str(root / "main.py"), "--db", str(database), "--calculate=1"],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.count("°F /") == 152


def test_services_import_without_loading_qt():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, "-c",
        "from facility_rating_app.services.equipment_service import EquipmentService; "
        "from facility_rating_app.services.facility_service import FacilityService; "
        "import sys; assert not any(name.startswith('PySide6') for name in sys.modules)"],
        cwd=root, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
