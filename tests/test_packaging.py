"""Exercise the release smoke-test entry point, including Windows file cleanup."""
from pathlib import Path
import subprocess
import sys


def test_smoke_entrypoint_isolated_from_launch_directory(tmp_path):
    script = Path(__file__).resolve().parents[1] / "main.py"
    result = tmp_path / "result.txt"
    completed = subprocess.run(
        [sys.executable, str(script), "--smoke-test", str(result)],
        cwd=tmp_path, capture_output=True, text=True, timeout=60,
    )
    report = result.read_text() if result.exists() else completed.stderr
    assert completed.returncode == 0, report
    assert report == "ok\n"
    assert list(tmp_path.iterdir()) == [result]
