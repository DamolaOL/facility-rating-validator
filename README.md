# Facility Rating Validator — Phase 6

Python 3.12+ prototype for transmission facility rating analysis. The authoritative
requirements are in [PROJECT_SPEC.md](PROJECT_SPEC.md). Phases 1–6 are implemented: normalized SQLite storage, demo data, a standalone
rating engine, equipment/facility management, and a PySide6 facility calculation
dashboard with persistent calculation snapshots, Excel equipment import/export, replacement scenario analysis, saved scenario history, reports, and desktop settings.

> Prototype engineering analysis tool. Results must be independently verified before operational use.

## Desktop downloads

Sign in to GitHub with an account that has read access to this private repository.

| Platform | Download | Checksum |
| --- | --- | --- |
| macOS (Apple Silicon) | [Download v0.6.4 (ZIP)](https://github.com/DamolaOL/facility-rating-validator/releases/download/v0.6.4/FacilityRatingValidator-0.6.4-macOS-arm64.zip) | [SHA-256](https://github.com/DamolaOL/facility-rating-validator/releases/download/v0.6.4/FacilityRatingValidator-0.6.4-macOS-arm64.zip.sha256) |
| macOS (Intel) | [Download v0.6.4 (ZIP)](https://github.com/DamolaOL/facility-rating-validator/releases/download/v0.6.4/FacilityRatingValidator-0.6.4-macOS-x64.zip) | [SHA-256](https://github.com/DamolaOL/facility-rating-validator/releases/download/v0.6.4/FacilityRatingValidator-0.6.4-macOS-x64.zip.sha256) |
| Windows (64-bit) | [Download v0.6.3 (ZIP)](https://github.com/DamolaOL/facility-rating-validator/releases/download/v0.6.3/FacilityRatingValidator-0.6.3-Windows-x64.zip) | [SHA-256](https://github.com/DamolaOL/facility-rating-validator/releases/download/v0.6.3/FacilityRatingValidator-0.6.3-Windows-x64.zip.sha256) |

Extract the entire ZIP before launching. On macOS, move the app to Applications.
On Windows, keep the extracted files together and open `FacilityRatingValidator.exe`.
These preview builds lack publisher signatures. The macOS app is also unnotarized.

## Ratings Tool Info guide workflow

The application supports the supplied utility export and replacement guide:

1. Choose **Import Excel…**, select the workbook and its data sheet, and
   load the preview. The two-row temperature/condition headers are detected
   automatically. Each equipment row expands to temperature rows for review.
   Position (or Equip Category) becomes the equipment name and Equip Type becomes its type.
   Seasonal temperature labels such as `95F (Summer)` are supported. If the title
   omits rating units, **MVA** is used by default. Select **A (amperes)** when the
   unlabelled source contains amps. An explicit unit cannot contradict the title. Distinct
   source rows remain distinct even when their position names match. Validation
   identifies original source rows and temperatures; no data is saved until confirmation.
2. For a utility report with a facility heading, the import review preselects
   **Create or update a facility** and fills in the facility name. Review or edit
   the name; Substation is optional. Confirm to create the facility and attach
   every imported or matched equipment record in the same transaction.
   If the name already exists, explicitly choose to replace an existing facility's
   equipment assignments or create a separate facility. Replacing assignments
   preserves catalog equipment and saved calculation/scenario history.
   Uncheck this option to import equipment only. Imports opened inside a facility
   form select equipment for that form instead of creating another facility.
3. In **Scenarios**, select an existing item and choose **Find by specifications…**.
   Breakers and line traps match voltage/current; CTs match voltage, maximum ratio,
   tap ratio and rating factor; conductors match voltage and type/size. All matches
   are listed for explicit selection. Assigned items and records without supplied
   ratings are excluded. Missing combinations require an approved repository import
   or manual entry; the application does not invent equipment rating curves.
4. For RelayThermal, enter voltage (kV) and current (A). **Create replacement using
   relay rule** generates MVA = A × kV × √3 / 1000 at every guide operating point,
   including LD. No separate LD input is required.
   For RelayTrip, enter the supplied MVA directly. Generated matrices have 304
   values; converted ratings are rounded to the nearest whole number. Creating a record does not apply it to
   the facility; calculate and review the replacement scenario first.
5. **Add/Edit equipment** now includes CT/conductor/relay specifications, a matrix
   unit selector defaulting to MVA for new equipment, and eight day/night conditions.
   The four legacy conditions are hidden in the editor; previously saved values remain preserved. Changing units converts
   entered matrix values using the entered positive voltage, rounded to the nearest whole
   number. The relay matrix button explicitly replaces the draft matrix using the
   entered relay specifications. A capacity edit alone does not regenerate ratings.
6. On **Reports**, select **Final facility rating format** and a saved calculation.
   The Excel output includes the facility heading and 38 temperature rows with eight
   ordered day/night columns, plus Summer (95°F), Light Load (60°F), and Winter
   (50°F) labels. Summary retains provenance and missing-data notes. Detailed reports
   remain available with all limiting and missing equipment.

Guide profiles evaluate Normal, LTE 4hr, STE 30min and LD 15min for both
day and night, in MVA (304 points). STE 2hr is excluded from new calculations,
matrix editing and the final facility report. Equipment Category is retained
separately from equipment type and included with limiting equipment in results
and reports. Historical calculation snapshots retain their original conditions.

Legacy four-condition amp records and saved history remain supported. Existing
databases gain an additive `equipment_profile` table at startup; the original
tables and snapshots are not rewritten. Profiles store the effective matrix unit
and specifications. Mixed A/MVA comparisons convert each amp-based item using its
own positive kV value and reject missing conversion voltage. Legacy conditions
are never silently mapped to day/night or different emergency durations. Existing
snapshots without profile fields load with legacy/A defaults.

Both equipment Excel round trips and immutable calculation/scenario snapshots
preserve units and specifications. Unit conversions during comparisons use a fixed
40-digit Decimal context; source ratings are kept unchanged. The full approved
equipment rating library must still be supplied.

## Setup and run

From this repository directory on macOS/Linux:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

Use a Python version of at least 3.12. On Windows, create the environment with
`py -3 -m venv .venv`, then activate it in PowerShell with
`.venv\Scripts\Activate.ps1`; the remaining commands are the same.

`python main.py` initializes the database and opens the desktop. It does not add demo
data automatically. Use `python main.py --cli` to list facilities without Qt. To seed an empty database and calculate all 152 operating points
for its first facility:

```sh
python main.py --seed-demo
python main.py --calculate 1
```

The demo contains **3 facilities and 15 equipment records**, including breakers,
buses, switches, conductors, and CTs. Each has 38 temperatures × 4 operating conditions.
All names and descriptions identify **DEMO / NON-ENGINEERING DATA**. Ratings are
stored fictional fixture matrices, not equipment formulas. Seeding a nonempty
database is skipped without modifying existing records. To use a separate demo file:

```sh
python main.py --db data/demo.sqlite3 --seed-demo --calculate 1
```

## Desktop workflow

1. Run `python main.py --seed-demo` once if you want fictional sample data.
2. Run `python main.py` to open the desktop.
3. Open **Equipment**. Search by name/code and combine type and voltage filters.
4. Use **Add equipment**, or select a row and choose **Edit equipment**. The rating
   matrix tab accepts supplied values; a blank cell explicitly means missing data.
   Select a rectangular range to copy with Cmd/Ctrl+C, or select a starting cell
   and paste Excel values with Cmd/Ctrl+V. Right-click offers the same actions.
   Paste follows the displayed temperature/condition order and current unit;
   copy values without Excel headers. Blank pasted cells clear existing values.
   Invalid numbers, negative/nonfinite values, uneven rows, and oversized ranges
   are rejected without changing any cells. Cmd/Ctrl+Z undoes a paste as one edit.
   Undo history applies to the current matrix; unit conversion or relay generation
   starts a new history. Changes persist only when equipment is saved.
5. Select a row and use **View details / ratings** for read-only inspection.
6. **Delete equipment** asks for confirmation and refuses to delete assigned equipment.
7. Open **Facilities**, choose **New facility**, enter its name and optional substation,
   optionally enter voltage, and check multiple equipment records. Search preserves
   checked selections even when they are hidden by a filter. Save the facility.
8. Select a facility and choose **Open / edit facility** to revise it or its equipment.
9. Select a facility and choose **Delete facility…** to permanently remove it and
   all its saved calculations, calculation results, and saved/applied scenarios.
   Confirm **Yes** to proceed; **No** is the default. Equipment assignments are
   removed, but equipment and ratings remain in the catalog. Other facilities and
   their history are unaffected. Wait for running operations to finish first.
   The confirmation shows calculation, scenario, and assignment counts. If the
   facility or its saved history changes while confirming, deletion is blocked
   until you review and confirm again.

Validation failures retain form values and show an inline error. Saves and deletions
show success messages. Facilities saved through the GUI require at least one equipment
record; the lower-level database can still contain drafts. The main Dashboard remains
a welcome page; Facilities and Calculations provide the facility rating dashboard.
History, Reports, and Settings complete the desktop workflow. The engineering disclaimer remains visible.

## Excel equipment workflow (Phase 4)

- On **Equipment**, choose **Export Equipment Template…** for a blank `.xlsx`
  workbook with column headings and an Instructions sheet.
- Enter one row per equipment/temperature. The first ten columns are Equipment
  Name, Equipment Code, Equipment Type, Voltage Level, Current Capacity,
  Temperature, Normal, LTE, STE, and Load Dump. Name and Type are required;
  metadata-only equipment is allowed. Temperature is °F and ratings default to MVA
  unless a unit is supplied. Capacity remains A and voltage is kV.
  Blank ratings stay missing; zero remains zero.
- **Import Excel…** reads `.xlsx` or `.xlsm`: select the file, sheet and header
  row, load a preview, map columns, and review validation. Check the confirmation
  box and click **Import equipment** to insert the entire batch atomically.
  No rows are written during preview or validation. Any error blocks the batch.
- Utility reports ignore obsolete Celsius rating blocks, even when the heading
  includes a Fahrenheit equivalent. Only Fahrenheit rating blocks are loaded.
  The 41 source metadata fields are mapped or retained, including verification,
  rating standards, sequence, source headings and notes. View retained information
  in the equipment dialog's **Source information** tab. Editing equipment and
  saving calculation/scenario snapshots preserves this information.
- Rows group by optional Equipment Key, otherwise code, Cascade ID, or the
  location/category/type/position/model identity, then name + type. Use distinct keys for distinct same-name equipment.
  Exported workbooks include keys automatically. Codes must be unique in the
  database. Imports first match Cascade Equip ID or equipment number, then use
  location/category/type plus position/model when available. IDs are not inferred
  from sequence numbers. Matching ignores case and extra spaces. Identical existing records are skipped. Changed matches,
  ambiguous existing matches, and duplicate identities within a workbook block the
  batch for review; imports never overwrite existing records. Records without IDs
  require location/category/type for matching. Previously imported utility rows can also be
  recognized from their stored location description and category/name. Keep codes as
  Excel text to retain leading zeroes. Dates use `YYYY-MM-DD`.
- **Reports → Equipment rating matrix** exports saved equipment with the source
  metadata columns followed by 304 Fahrenheit day/night rating columns in MVA.
  The Excel layout has separate temperature and condition headers; CSV uses
  combined headers. Missing ratings remain blank, zeros stay zero. Source units
  and provenance are included; this is a generated report, not an approval certificate.
- Mapped formulas/error cells, conflicting metadata, duplicate temperatures,
  invalid or lossy numbers, and missing required fields are reported with source
  row numbers. Supply rating values directly; the importer evaluates no formulas.
- **Export filtered equipment…** exports all records matching the current search,
  type and voltage filters, including their matrices. Clear filters to export all.
  Additional conditions use `Rating: CONDITION` headers. Values exceeding Excel's
  15-digit precision are written as exact decimal text for lossless reimport.
- A facility form has **Add equipment** and **Import Excel…** buttons. Completing
  either returns to the unsaved form, preserves its fields and prior selections,
  and selects the new equipment immediately. Newly created equipment stays in the
  repository even if the facility form is later cancelled.

Workbook processing and database imports run in background workers. The dialogs
remain open until the operation finishes. Excel parsing and validation are Qt-free
in `services/excel_service.py`; insertion uses the existing equipment service and
repositories in one transaction. Replacement scenarios are available on the separate Scenarios page.

## Replacement and removal scenarios

1. Open **Scenarios** and select a facility and assigned equipment. Choose **Replace**
   and an unassigned replacement, or **Remove** with no replacement. Click **Add change**
   for each operation. You can combine multiple replacements and removals. Use
   **Remove selected change** to correct the list. At least one equipment item must remain;
   an item cannot be changed twice and each replacement must be distinct. **Add equipment…** and
   **Import Excel…** return here with the new equipment available for selection.
2. Click **Calculate scenario**. The engine calculates current and proposed matrices
   independently across every temperature × condition. No assignment or history is
   changed during preview. Select a condition for the before/after chart; the table
   contains all conditions, differences, and all current/proposed co-limiters.
3. Differences are proposed minus current. Percentage change is difference/current
   × 100, displayed to two decimal places. A zero current rating makes percentage
   change undefined; missing current or proposed data makes both changes unavailable.
   Missing data is never plotted as zero or counted as improvement/unchanged.
4. **Discard Scenario** clears the queued changes and preview without changing the facility.
5. **Apply scenario** requires explicit confirmation. The service rejects previews
   if facility assignments, metadata, equipment ratings, or the calculation grid have
   changed. Calculate and review again in that case.
6. Applying saves a current calculation snapshot, changes the `FacilityEquipment`
   assignments for all queued changes, and saves a new proposed calculation in one transaction. Both snapshots
   are labeled with the old/new equipment IDs in history. Any failure rolls back the
   entire operation. Previous history and the old repository equipment remain intact.
   The application then opens the updated facility dashboard.

Scenario previews remain temporary until **Save scenario** or **Apply scenario**.
Saved and applied scenarios have independent immutable snapshots in History.
Discard clears the working preview; it does not delete saved history. Applied
before/after results are also retained as immutable calculation history. All comparisons and deterministic insight generation
are Qt-free in `services/scenario_service.py`; widgets only render results and invoke
services through background workers.

## History, reports, and settings (Phase 6)

- **History** has Calculations and Scenarios tabs showing facility, UTC date,
  equipment count, status, and notes. Select a row and choose **Open saved results**
  (or double-click) to open its immutable report. History remains accessible after
  the live facility or equipment is deleted.
- **Save scenario** archives a preview without changing assignments or creating
  facility calculation runs. **Apply scenario** automatically archives the
  applied scenario and links its before/after calculation IDs in the same transaction.
  Older Phase 5 replacements remain available as labeled before/after calculation
  snapshots; scenario records created in Phase 6 are listed in the Scenarios tab.
- **Reports** supports Calculation results, Facility rating table, Facility equipment,
  and Scenario comparison. Choose a saved record, then **Load report**. Export as
  Excel (`.xlsx`) or CSV. The facility dashboard also exports its displayed rating
  table directly. These exports use saved snapshots, never mutable live ratings.
- Excel reports contain Summary and Results sheets. CSV includes provenance and
  disclaimer columns on each row. Temperatures are °F, ratings/capacities are A,
  and voltages are kV. Blank rating/difference cells mean missing or undefined;
  zero remains zero. All co-limiters and missing-equipment identities are included.
  Exact decimals exceeding Excel's numeric precision are written as text. Textual
  spreadsheet expressions remain literal in Excel and receive an apostrophe prefix
  in CSV to prevent evaluation. CSV exports are reports, not equipment-import templates.
- Exports write to a temporary file and atomically replace the destination after
  success. File dialogs confirm overwrites. Long loading/export/import operations
  show progress, run off the UI thread, and prevent closing their active owner.
- **Settings** persists the default reference temperature, export directory, and
  diagnostic logging level. Preferences affect desktop presentation; they do not
  change engineering matrices, units, grid dimensions, or historical snapshots.
  Restore defaults requires confirmation. Validation errors preserve the form.

For `--db data/facility_ratings.sqlite3`, settings are stored in
`data/facility_ratings.settings.json`; desktop logs are in
`data/facility_rating.log` (2 MB per file, three rotated backups). Invalid settings
fall back to defaults with a visible warning and are not overwritten automatically.
The default reference applies when the calculation dashboard first loads a result.
CLI calculations remain a headless preview and do not create saved calculation runs.

## End-to-end demo

1. Create isolated fixtures with
   `python main.py --db data/demo.sqlite3 --seed-demo`.
2. Open `python main.py --db data/demo.sqlite3` and inspect Equipment and Facilities.
3. On Calculations, select a facility and **Calculate and save**.
4. On Scenarios, choose an assigned item and an unassigned replacement. Calculate,
   compare the chart/table, and **Save scenario**. Apply only after reviewing the
   confirmation; the updated dashboard opens automatically.
5. Open History to revisit both saved calculations and the scenario. Open a report
   and export Excel or CSV. Change desktop preferences on Settings if desired.

## Facility calculations and history

1. Open **Calculations** and select a facility, or select a facility on the Facilities
   page and click **Ratings / dashboard**.
2. Review the assigned equipment. If a saved run is displayed, use **Review current
   equipment** to inspect current assignments rather than historical ones.
3. Use **Edit facility / equipment** to add/remove existing equipment if needed.
4. Optionally enter notes and click **Calculate and save**. A worker thread calculates
   the entire configured grid and saves the run in one transaction. Progress is shown;
   the window cannot close while the calculation is saving.
5. Inspect the facility information, four summary cards, rating profile chart,
   limiting-equipment distribution, equipment composition, and detailed rating table.
   Select a reference temperature to change the cards. Scroll down for the full table;
   it also supports sorting, horizontal scrolling, and resizable columns.
6. Choose a saved calculation to reopen its historical dashboard. The latest run is
   displayed initially. Saved metadata and equipment lists are explicitly labeled as
   snapshots, and the last-calculated date identifies the latest run for that facility.

Co-limiting equipment are all displayed and each counted in the distribution; totals
can exceed the number of complete points. Incomplete points show **Incomplete**,
identify missing equipment, and include warnings. They do not produce provisional
ratings or zeros. Profile lines break at missing points. A supplied zero remains valid.

New runs always load current supplied matrices. Existing runs retain their original
facility information, equipment metadata, matrices, limiters, warnings, dimensions,
and notes after live data changes. Runs are not edited or overwritten by the service.
An incomplete calculation is saved as INCOMPLETE; an invalid/empty facility or failed
transaction creates no run. The legacy `--calculate` CLI still prints results without
saving history; the desktop workflow and CalculationService persist runs.

## Tests

```sh
python -m pytest -q
```

Tests cover minima, changing limiters, all co-limiters, missing values, zero ratings,
empty facilities, configurable temperatures/conditions, negative temperatures,
invalid input, duplicate records, units, and independent replacement equipment sets.
Database integration tests exercise initialization, transactions, seed persistence,
foreign keys, uniqueness, deletion behavior, and the repository-to-engine boundary.
Replacement tests cover preview isolation, co-limiters, missing values, zero baselines,
stale inputs, atomic application, retained history, and confirmed GUI application.
Service tests cover CRUD, filters, transactional rollback, and assignment validation.
Qt tests run offscreen and exercise navigation, forms, rating edits, selection retention,
and deletion confirmation. Phase 3 adds snapshot round-trip and immutability checks,
co-limiter aggregates, missing-data chart gaps, atomic rollback, upgrades from Phase 2
tables, and background calculation/dashboard/history tests, including safe window
closure. Phase 4 covers Excel round trips, row validation, atomic import conflicts,
wizard confirmation, background exports, and adding/importing within facility forms.
Phase 6 adds snapshot persistence, history after deletion, report exports, settings,
logging, malformed-history recovery, and GUI export-button tests. Tests use temporary
databases, never the local demo database.

## Architecture

```text
main.py
facility_rating_app/
  cli.py
  config/
    constants.py
    settings.py
    logging_config.py
  models/
    rating.py
    catalog.py
    calculation.py
    calculation_validation.py
    scenario.py
    history.py
  database/
    database.py
    models.py
    types.py
    seed.py
    calculation_snapshot.py
    scenario_snapshot.py
    repositories/
      facility_repository.py
      equipment_repository.py
      calculation_repository.py
  services/
    rating_engine.py
    equipment_service.py
    facility_service.py
    common.py
    calculation_service.py
    dashboard_service.py
    excel_service.py
    scenario_service.py
    history_service.py
    report_service.py
    report_export.py
    export_utils.py
    preferences_service.py
  gui/
    app.py
    main_window.py
    theme.py
    calculation_worker.py
    operation_worker.py
    pages/
      dashboard_page.py
      equipment_page.py
      facilities_page.py
      facility_detail_page.py
      scenario_page.py
      history_page.py
      reports_page.py
      settings_page.py
    dialogs/
      equipment_dialog.py
      facility_dialog.py
      excel_import_dialog.py
      excel_export_dialog.py
      operation_dialog.py
    widgets/
      common.py
      rating_grid.py
      equipment_selector.py
      metric_card.py
      rating_chart.py
      rating_results_table.py
      scenario_chart.py
      async_page.py
      report_export_buttons.py
  resources/
    demo_ratings.json
tests/
  test_rating_engine.py
  test_database.py
  test_cli.py
  test_catalog_services.py
  test_gui.py
  test_calculation_service.py
  test_calculation_gui.py
  test_excel_service.py
  test_excel_gui.py
  test_scenario_service.py
  test_scenario_gui.py
  test_phase6_services.py
  test_phase6_gui.py
pyproject.toml
requirements.txt
PROJECT_SPEC.md
README.md
```

Package directories also contain `__init__.py` files. `models/rating.py` defines
immutable input/result dataclasses and validation errors. `RatingEngine` consumes
these objects without importing SQLAlchemy or Qt. The repository loads persisted
matrices into detached domain objects, so calculations can run after the session
closes. The CLI wires up the database and engine. Qt pages and dialogs call
EquipmentService and FacilityService using detached records from `models/catalog.py`.
Services own validation and transactions, and repositories perform lookups. The GUI
composition root wires the dependencies; widgets contain no SQLAlchemy queries or
calculation logic. `CalculationService` creates detached input snapshots, invokes
RatingEngine once, and atomically persists results. `dashboard_service.py` computes
only display aggregates, with Qt Charts rendering those values. Each background run
opens its own database session in its worker thread.

For every configured temperature/condition pair, the engine returns the minimum
rating and **all** equipment with that exact value. It uses Decimal values for
comparisons. Missing rows or explicit `None` values yield `INCOMPLETE`, a null
facility rating, every missing equipment reference, and a readable warning.
No provisional minimum is presented. Zero is a valid supplied rating. Empty
facilities, duplicate inputs, invalid numbers, and unsupported units raise
`RatingValidationError`. There is no interpolation or formula-derived data.

The default grid is 130°F through -55°F in 5°F increments, with NORMAL, LTE, STE,
and LOAD_DUMP. Pass other temperatures or condition names to `RatingEngine` to
configure a different grid. Only amperes are currently supported; other units
must be converted explicitly before supplying data.

## Database

For instructions on building and publishing desktop packages, see [Building and releasing](docs/RELEASING.md).

The default database is `facility_ratings.sqlite3` in a persistent per-user folder:

- macOS: `~/Library/Application Support/FacilityRatingValidator/`
- Windows: `%LOCALAPPDATA%\FacilityRatingValidator\` (fallback: `~/AppData/Local/FacilityRatingValidator/`)
- Linux: `$XDG_DATA_HOME/FacilityRatingValidator/` (fallback: `~/.local/share/FacilityRatingValidator/`)

Desktop settings (`facility_ratings.settings.json`) and rotating logs
(`facility_rating.log`) live alongside the database. Settings are written when
saved in the Settings page. This storage is independent of the launch directory
and remains outside the installed application or a temporary bundle extraction.

Override the database with `--db PATH` or `FACILITY_RATING_DB`; the command-line
option takes precedence. Relative overrides are relative to the working directory;
`~` is expanded consistently for the database, settings, and logs. A blank database
environment variable uses the default. Linux ignores relative `XDG_DATA_HOME` values.
Parent directories and missing tables are created automatically.

**Existing installations:** the old `data/facility_ratings.sqlite3` is left intact
and is not automatically migrated. To continue using it, launch with
`python main.py --db /absolute/path/to/data/facility_ratings.sqlite3`.
To adopt the new default, close the app, back up the old database, then copy it
and its matching `.settings.json` file (if present) into the folder above before
launching without `--db`. Do not overwrite an existing destination database.
Without an override or copied database, the new location starts with an empty catalog.

SQLAlchemy 2 manages sessions and transactions; SQLite foreign keys are enabled
on every connection. Reads use real SQLite transactions, so a calculation cannot
mix metadata and ratings from different database snapshots. A conflicting concurrent
write may require retrying the calculation; failed writes roll back rather than saving
a partial run. Automatic creation does not migrate an existing schema.

The catalog models are Equipment, EquipmentRating, Facility, and FacilityEquipment.
Phase 3 adds FacilityCalculation and FacilityCalculationResult. Initialization creates
these new tables alongside the existing Phase 2 data without replacing it.
Ratings are rows keyed uniquely by equipment, temperature, and condition.
Equipment codes and facility/equipment assignments are unique. Optional metadata
is nullable. A missing persisted rating is represented by an absent row, never zero.
Stored numeric columns support up to four decimal places for temperature,
voltage, and capacity, and six for ratings. SQLite is not an exact-decimal storage
backend: numeric validators reject out-of-range values and any value that would
change during its float/scale round trip. They never silently round supplied data.
These guards apply to ORM writes and SQLAlchemy typed statements; direct external
SQL writes bypass application validation. Existing catalog tables require no schema change.
Names, codes, and conditions must be nonblank and have no surrounding whitespace. Timestamps use naive UTC values. Units are °F, kV, and A.

Deleting a facility removes its associations but preserves repository equipment.
Deleting assigned equipment is restricted. Empty facilities can exist as drafts,
but the engine refuses to calculate them. The seed operation is transactional
and intended only for empty databases. Calculation results use exact decimal text
storage, with one row per run/temperature/condition. Versioned JSON snapshots store
input matrices and metadata, with decimal values represented as strings. Co-limiters
and missing-equipment references are snapshots rather than joins to mutable equipment.
Deleting a live facility sets the run's facility foreign key to NULL without deleting
its history. The global History page lists detached runs and scenarios as well as
records for current facilities. The calculation dashboard selector is facility-specific. Timestamps display UTC.
No historical record is automatically recalculated. Saved runs are structurally
validated before display (dimensions, statuses, assignments, references, numeric
values, and missing-data consistency). Invalid history produces a readable error
and clears previously displayed results; this validation does not recompute ratings.

## Scope and limitations

This completes the six-phase local prototype. PDF reports, CSV equipment import,
cloud/network services, multi-user editing, and IEEE formula generation are outside
this prototype. SQLite schema initialization adds missing tables automatically;
back up the database before upgrades. It is not a general schema migration system.
No supplied engineering value is inferred from a formula or silently filled in.

The UI keeps SQL and engineering calculations in services. Report preparation,
scenario snapshots, export writers, preferences, and logging are separate modules;
shared workers handle progress and safe shutdown. Existing calculation/dashboard
classes were retained to avoid a large architectural rewrite.
