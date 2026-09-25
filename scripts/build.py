"""Build, smoke-test, and archive the application on the target operating system."""
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
NAME = "FacilityRatingValidator"


def main():
    if sys.platform not in {"darwin", "win32"}:
        raise SystemExit("Build on macOS or Windows; cross-compilation is not supported.")
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    tag = os.environ.get("GITHUB_REF", "")
    if tag.startswith("refs/tags/") and tag != f"refs/tags/v{version}":
        raise SystemExit(f"Release tag must match project version v{version}")
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    # Keep PyInstaller's writable cache out of the installed application/user data.
    environment = dict(os.environ, PYINSTALLER_CONFIG_DIR=str(build / "pyinstaller-cache"))
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm",
        "--windowed", "--onedir", "--name", NAME,
        "--distpath", str(ROOT / "dist"), "--workpath", str(build / "pyinstaller"),
        "--specpath", str(build), "--paths", str(ROOT),
        "--collect-data", "facility_rating_app",
        "--hidden-import", "sqlalchemy.dialects.sqlite",
        "--hidden-import", "openpyxl",
        str(ROOT / "main.py"),
    ], cwd=ROOT, env=environment, check=True)
    mac = sys.platform == "darwin"
    bundle = ROOT / "dist" / (f"{NAME}.app" if mac else NAME)
    executable = bundle / (f"Contents/MacOS/{NAME}" if mac else f"{NAME}.exe")
    with tempfile.TemporaryDirectory(prefix="facility-rating-build-") as temporary:
        result = Path(temporary) / "result.txt"
        completed = subprocess.run([str(executable), "--smoke-test", str(result)],
                                   cwd=temporary, timeout=120)
        report = result.read_text(encoding="utf-8") if result.exists() else "No smoke-test report was written."
        if completed.returncode != 0 or report.strip() != "ok":
            raise RuntimeError(f"Packaged smoke test failed:\n{report}")
    architecture = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(
        platform.machine().lower(), platform.machine().lower())
    release = ROOT / "release"
    release.mkdir(exist_ok=True)
    archive = release / f"{NAME}-{version}-{'macOS' if mac else 'Windows'}-{architecture}.zip"
    if archive.exists():
        archive.unlink()
    if mac:
        # ditto preserves the framework symlinks and executable permissions.
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent",
                        str(bundle), str(archive)], check=True)
    else:
        shutil.make_archive(str(archive.with_suffix("")), "zip", bundle.parent, bundle.name)
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    print(f"Verified package: {archive}")


if __name__ == "__main__":
    main()
