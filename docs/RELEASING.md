# Building and releasing

Build on the target operating system. Users of the ZIP packages do not need Python.
The build includes application code and the fictional demo resource, never the working
database or local settings. Normal launches do not seed demo data.

## macOS

From the project directory:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install '.[test,build]'
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
.venv/bin/python scripts/build.py
```

The application is `dist/FacilityRatingValidator.app`. The ZIP and SHA-256 checksum
are in `release/`, named with the project version and the Python process architecture.
Use an arm64 Python for Apple Silicon or x64 Python for Intel. The CI matrix builds
these separately; neither package is a universal binary. Extract the ZIP, then copy
the `.app` to Applications. Data remains in the per-user location described in README.

## Windows x64

With Python 3.12 x64 installed, run in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install ".[test,build]"
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q
Remove-Item Env:QT_QPA_PLATFORM
.\.venv\Scripts\python.exe scripts/build.py
```

The executable is `dist\FacilityRatingValidator\FacilityRatingValidator.exe`.
Distribute the ZIP from `release/`. Users must extract the **entire folder** before
opening the executable; its `_internal` dependencies must stay beside it.

## Verification

The build script smoke-tests the actual packaged executable from a temporary working
directory before creating a ZIP. It loads the bundled demo resource, calculates a
facility, checks SQLite integrity, writes and reads Excel with pandas/openpyxl, and
launches the Qt desktop. All smoke-test data is temporary. A failed or timed-out check
stops the build. ZIPs have adjacent SHA-256 checksum files.

Also perform the guide-import, calculation, scenario, export, and reopen checks from
README on clean target machines without Python. Offscreen checks do not replace
interactive testing or establish compatibility with every OS version.

## GitHub downloads

The repository is https://github.com/adeniyi12/facility-rating-validator.
The `Desktop packages` Actions workflow builds Apple Silicon macOS, Intel macOS,
and Windows x64 independently. Run it manually to get Actions artifacts without a
release, or push a version tag matching `pyproject.toml` (for example `v0.6.3`).
When all tests and packaged smoke checks pass, the tag workflow creates a **draft**
release with the ZIPs and checksums. Inspect the assets, then publish the release.

The source repository remains private. Public downloads are published separately
in `adeniyi12/facility-rating-validator-downloads`, containing only installation
instructions and release packages. The shareable release page is:

`https://github.com/adeniyi12/facility-rating-validator-downloads/releases/tag/v0.6.3`

Direct downloads follow:

`https://github.com/adeniyi12/facility-rating-validator-downloads/releases/download/v0.6.3/FacilityRatingValidator-0.6.3-Windows-x64.zip`

Use `macOS-arm64` or `macOS-x64` in place of `Windows-x64` for Mac downloads.
These public links require no GitHub account. The existing workflow still creates
draft releases in the private source repository. For future versions, download the
approved ZIPs and checksums, verify their SHA-256 values, and publish those assets
in the public downloads repository. Update its README links to the new version.
Do not copy source commits, working databases, or local settings into that repository.

## Signing

Current packages are unsigned previews: macOS uses PyInstaller's ad-hoc signing,
not an Apple Developer ID identity, and is not notarized. Windows has no publisher
signature. Operating systems may warn about or block downloaded packages.

Before broad public distribution, configure an Apple Developer ID certificate,
notarize and staple the Mac app before archiving, and sign the Windows executable
with your publisher certificate before archiving. Certificates and credentials
must be supplied securely; do not commit them. Recreate checksums after signing.
No signing identity or credentials are included in this project.

References: [PyInstaller packaging](https://pyinstaller.org/en/stable/usage.html),
[GitHub runner platforms](https://docs.github.com/en/actions/reference/runners/github-hosted-runners),
[Apple Developer ID](https://developer.apple.com/developer-id/).
