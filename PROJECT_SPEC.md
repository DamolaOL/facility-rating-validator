# Facility Rating Validator — Master Project Specification

This document is the authoritative project specification. The supplied master requirements are preserved verbatim below.

## Authorized guide extension (September 2026)

The user authorized implementing the reviewed `Ratings Tool Info.xlsx` guide.
This extends the original amp-only, four-condition prototype with explicit MVA
units, ten day/night-duration conditions, native wide-export import, structured
equipment specifications and repository lookup, the supplied relay conversion and
constant-matrix rules, and the guide's final report layout. Legacy records and
history remain supported. Missing source data, especially STE 2hr, stays missing.
The workbook's illustrative final numbers are not substituted for calculated minima.
No unsupplied breaker, CT, conductor or line-trap engineering formulas are inferred.

## Implementation scope and sequencing

Implement this project phase by phase, following Section 36. Creation of this specification does not authorize starting implementation. Begin each phase only when requested by the user. Section 43 describes the initial implementation work once that work is requested.

---

You are a senior Python software engineer and desktop application architect.

Build a complete Python desktop application for electrical transmission facility rating analysis.

The application should use Python for both the GUI and application/backend logic.

Use:

* Python 3.12+
* PySide6 / Qt for the desktop GUI
* SQLite for the initial local database
* SQLAlchemy ORM for database access
* pandas and openpyxl for Excel import/export
* matplotlib or Qt-compatible charting for dashboard visualizations
* pytest for automated testing

The application should be structured professionally so that the calculation engine, database layer, and GUI are separated from one another.

Do not build the entire application as one Python file.

The goal is to create a working engineering prototype that can later be expanded into a production system.

# 1. APPLICATION PURPOSE

The application manages electrical equipment and calculates transmission facility ratings.

A transmission facility consists of multiple electrical equipment/components such as:

* Circuit breakers
* Disconnect switches
* Buses
* Bus ties
* Conductors
* Current transformers
* Line traps
* Circuit switchers
* Other transmission/substation equipment

Each piece of equipment has ratings across multiple temperatures and operating conditions.

The facility rating at any temperature and operating condition is determined by the MOST LIMITING equipment.

In other words:

FACILITY RATING = MINIMUM rating of all equipment assigned to the facility for that temperature and operating condition.

The equipment that produces that minimum value is the LIMITING EQUIPMENT.

Example:

For a facility at 130°F under Normal operation:

Overhead Conductor = 1,389 A
Disconnect Switch = 1,578 A
4-inch Bus = 1,289 A
Circuit Breaker = 3,217 A

The facility rating is:

1,289 A

The limiting equipment is:

4-inch Bus

The same comparison must be performed independently for every temperature and every operating condition.

# 2. RATING DIMENSIONS

The application must support multiple temperatures.

For the initial prototype, use a temperature range from:

130°F down to -55°F

in 5°F increments.

Make the temperature list configurable rather than hardcoding the calculation engine around exactly this range.

The application must support these operating conditions:

* Normal
* Long-Term Emergency (LTE)
* Short-Term Emergency (STE)
* Load Dump

The architecture should make it easy to add additional operating conditions later.

Every equipment record may therefore have a rating matrix similar to:

Temperature | Normal | LTE | STE | Load Dump

130 | value | value | value | value
125 | value | value | value | value
120 | value | value | value | value
...
-55 | value | value | value | value

Each equipment therefore contains many rating values.

# 3. MAIN APPLICATION CONCEPT

The system should be divided conceptually into:

1. Equipment Repository
2. Facility Management
3. Facility Rating Calculation
4. Replacement / Scenario Analysis
5. Dashboard and Visualization
6. Reports and Export

The equipment repository should exist independently of facilities.

Equipment can be created once and reused across facilities.

# 4. EQUIPMENT REPOSITORY

Create an Equipment module.

Each equipment record should contain fields such as:

* id
* equipment_name
* equipment_code
* equipment_type
* voltage_level
* current_capacity
* manufacturer
* model
* description
* installation_date, optional
* created_at
* updated_at

Not every field will apply to every equipment type, so allow optional values.

The user must be able to:

* View all equipment
* Search equipment
* Filter equipment
* Add equipment manually
* Import equipment from Excel
* View equipment details
* Edit equipment
* Delete equipment with confirmation
* View its complete rating matrix
* Export equipment data

Filters should support at least:

* Equipment type
* Voltage level
* Current capacity
* Name/code search

# 5. EQUIPMENT RATING MODEL

Do not store all temperatures as separate database columns.

Use a normalized rating model.

Suggested structure:

Equipment

* id
* name
* code
* equipment_type
* voltage_level
* current_capacity
* etc.

EquipmentRating

* id
* equipment_id
* temperature_f
* condition
* rating_value

Example:

equipment_id = 5
temperature_f = 130
condition = "NORMAL"
rating_value = 1289

Then another record:

equipment_id = 5
temperature_f = 130
condition = "LTE"
rating_value = 1450

Use enums or constants for operating conditions where appropriate.

Ensure there is a uniqueness constraint for:

equipment_id + temperature + condition

to avoid duplicate ratings.

# 6. EXCEL EQUIPMENT IMPORT

Users must be able to import equipment and rating data from Excel.

Build an import wizard.

The import should:

1. Allow selecting an Excel file.
2. Load the workbook.
3. Display available sheets if multiple sheets exist.
4. Display a preview of the selected data.
5. Allow column mapping where necessary.
6. Validate the input.
7. Show errors before committing.
8. Save valid equipment and ratings into the database.

Because real engineering reports may contain additional metadata columns, the importer must NOT assume that the rating columns are always the first columns.

The importer should allow relevant columns to be identified while ignoring unrelated columns.

For the prototype, support a clean template as well.

Create an example import format such as:

Equipment Name
Equipment Code
Equipment Type
Voltage Level
Current Capacity
Temperature
Normal
LTE
STE
Load Dump

If multiple rows represent the same equipment at different temperatures, group them correctly.

Also provide an "Export Template" button so users can download/create a blank Excel template that demonstrates the required format.

# 7. FACILITY MANAGEMENT

Create a Facility module.

Facility fields should include:

* id
* facility_name
* facility_code, optional
* substation_name
* voltage_level, optional
* description, optional
* created_at
* updated_at

Create a many-to-many relationship between Facility and Equipment.

Use an association table similar to:

FacilityEquipment

* id
* facility_id
* equipment_id
* added_at

The user should be able to:

* Create a facility
* Enter facility name
* Enter substation
* Enter optional voltage level
* Search the equipment repository
* Select equipment that belongs to the facility
* Add multiple pieces of equipment
* Remove selected equipment
* Save the facility
* Edit facility details later
* Add additional equipment later

# 8. ADDING MISSING EQUIPMENT DURING FACILITY CREATION

This workflow is important.

While creating/editing a facility, the user searches for equipment in the repository.

If required equipment does not exist, display:

"No matching equipment found."

and provide:

"+ Add Equipment"

The user should be able to add the missing equipment without abandoning the facility workflow.

Allow:

* Manual creation
  OR
* Excel upload

After successfully adding the equipment:

* save it to the Equipment Repository
* return to the facility workflow
* automatically make it available for selection
* preferably automatically select it

# 9. FACILITY RATING CALCULATION ENGINE

Create the calculation logic completely separately from the GUI.

Create a service/class such as:

RatingEngine

The engine should accept:

* facility
* list of equipment
* rating matrices

It should calculate, for EVERY temperature and operating condition:

facility_rating = minimum equipment rating

It should also identify:

limiting_equipment

Return structured results.

Example:

{
"temperature": 130,
"condition": "NORMAL",
"facility_rating": 1289,
"limiting_equipment_id": 5,
"limiting_equipment_name": "BUS-01"
}

Perform this for all temperature × operating-condition combinations.

Do not assume the same equipment is limiting at every temperature.

Different equipment may become limiting under different temperatures or conditions.

# 10. MISSING DATA RULES

The engine must handle missing ratings safely.

Do NOT silently treat missing values as zero.

If an equipment does not have the required rating for a temperature/condition:

* mark the calculation as incomplete for that point
* identify which equipment is missing data
* show a warning to the user

Example:

"Facility rating cannot be confidently calculated at 105°F / LTE because CB-102 does not contain an LTE rating for 105°F."

The application should prevent misleading engineering results.

# 11. RATING CALCULATION SCREEN

Create a workflow called:

Calculate Facility Rating

The user should be able to:

1. Select an existing facility.
2. Review its equipment.
3. Add/remove equipment if necessary.
4. Run the calculation.
5. View the result.

The system should save calculation runs.

Create something like:

FacilityCalculation

* id
* facility_id
* calculated_at
* notes
* status

And:

FacilityCalculationResult

* id
* calculation_id
* temperature
* condition
* facility_rating
* limiting_equipment_id

This allows calculation history.

# 12. FACILITY DETAIL DASHBOARD

Do not make the result screen only a large table.

The facility detail page should have a dashboard.

At the top show facility information:

Facility Name
Substation
Voltage Level
Number of Equipment
Date Last Calculated

Then display summary cards.

Example:

NORMAL RATING
1,420 A
at 130°F

LTE RATING
1,580 A
at 130°F

STE RATING
1,720 A
at 130°F

LOAD DUMP
1,910 A
at 130°F

Allow the headline/reference temperature to be selectable if practical.

# 13. DASHBOARD VISUALIZATION

Create at least these visualizations.

## A. Rating Profile Chart

X-axis:

Temperature °F

Y-axis:

Facility Rating

Display separate lines for:

* Normal
* LTE
* STE
* Load Dump

This lets engineers see how facility capacity changes with temperature.

## B. Limiting Equipment Distribution

Show which equipment is the limiting element most frequently.

Example:

BUS-01    21 conditions
DS-04     11 conditions
CB-06      6 conditions

A horizontal bar chart is acceptable.

## C. Equipment Composition

Show facility equipment counts by type.

Example:

Breakers: 3
Disconnect Switches: 4
Conductors: 2
Buses: 3
Current Transformers: 2

Use either a small chart or summary cards.

# 14. DETAILED RATING TABLE

Below the dashboard, include a full rating table.

Recommended structure:

Temperature | Normal | Normal Limiter | LTE | LTE Limiter | STE | STE Limiter | Load Dump | Load Dump Limiter

Example:

130 | 1420 | BUS-01 | 1580 | BUS-01 | 1720 | DS-04 | 1910 | DS-04

125 | 1445 | BUS-01 | 1602 | BUS-01 | 1750 | DS-04 | 1935 | DS-04

Continue through every supported temperature.

The table should support:

* Sorting
* Scrolling
* CSV export
* Excel export

# 15. FACILITY INSIGHTS

Generate deterministic insights based on the calculation results.

Do not use generative AI for the initial prototype.

Examples:

"BUS-01 is the primary limiting equipment and limits 47% of calculated operating points."

"The facility rating increases as ambient temperature decreases."

"Three different components limit the facility across the evaluated operating range."

"DS-04 becomes the limiting component under STE conditions between 85°F and 40°F."

Only generate statements that can be directly calculated from the data.

# 16. EQUIPMENT REPLACEMENT / SCENARIO ANALYSIS

Create a separate scenario workflow.

This feature allows engineers to simulate replacing an existing equipment without immediately modifying the actual saved facility.

Workflow:

1. Select facility.
2. Select equipment to replace.
3. Select replacement equipment from repository.
4. If replacement equipment does not exist, allow adding/importing it.
5. Run scenario.
6. Compare current ratings against proposed ratings.
7. Show limiting equipment before and after.
8. Allow user to discard or apply the replacement.

Do NOT modify the original facility until the user explicitly chooses:

"Apply Replacement"

# 17. REPLACEMENT CALCULATION LOGIC

For a replacement scenario:

Current facility equipment:

E1, E2, E3, OLD_EQUIPMENT, E5

Proposed facility equipment:

E1, E2, E3, NEW_EQUIPMENT, E5

Run RatingEngine independently against both sets.

Then compare each:

temperature × condition

Return:

* old rating
* new rating
* absolute change
* percentage change
* old limiting equipment
* new limiting equipment

Example:

130°F / Normal

Old rating: 540
New rating: 678
Change: +138
Percent change: +25.56%

Old limiter: CB-06
New limiter: DS-04

# 18. SCENARIO DASHBOARD

Provide a before-vs-after dashboard.

Cards can include:

Current Facility Rating
Proposed Facility Rating
Change
Current Limiter
Proposed Limiter

Add a comparison chart.

X-axis:

Temperature

Y-axis:

Rating

Allow comparing:

Current Normal
Proposed Normal

and similarly other operating conditions.

Provide a table:

Temperature | Condition | Current | Proposed | Difference | % Change | Current Limiter | Proposed Limiter

# 19. SCENARIO INSIGHTS

Generate insights such as:

"Replacing CB-06 increases the Normal facility rating at 130°F from 540 A to 678 A."

"CB-06 is no longer limiting after the replacement."

"DS-04 becomes the new primary limiting component."

"The proposed replacement improves 29 of 38 Normal temperature points."

"The proposed replacement produces no rating change across 7 operating points because another component is already limiting."

Again, insights must be deterministic and derived from calculation results.

# 20. APPLYING A REPLACEMENT

If the user presses:

Apply Replacement

show a confirmation dialog.

If confirmed:

* remove the old equipment from FacilityEquipment
* add the replacement equipment
* preserve the previous scenario/calculation history
* run a new facility calculation
* refresh the dashboard

Do not delete the old equipment from the repository.

# 21. MAIN GUI NAVIGATION

Create a professional desktop application layout.

Use a left sidebar.

Main pages:

Dashboard
Facilities
Equipment
Calculations
Scenarios
Reports
Settings

Suggested layout:

---

Sidebar        | Main Content
|
Dashboard      |
Facilities     |
Equipment      |
Calculations   |
Scenarios      |
Reports        |
Settings       |
----------------

Use a clean modern engineering/business interface.

Avoid an overly decorative design.

Prioritize:

* readability
* clear tables
* logical forms
* consistent spacing
* clear button hierarchy
* clear engineering units
* useful validation messages

# 22. APPLICATION DASHBOARD

The main dashboard should show high-level system information.

Cards:

Total Facilities
Total Equipment
Calculations Performed
Saved Scenarios

Also show:

Recent Facilities
Recent Calculations
Recent Replacement Scenarios

Optionally:

Most Frequently Limiting Equipment

# 23. FACILITIES PAGE

Display facilities in a searchable table.

Columns:

Facility Name
Substation
Voltage
Equipment Count
Latest Rating
Last Calculated
Actions

Actions:

Open
Edit
Calculate
Run Scenario
Delete

Provide:

"+ New Facility"

# 24. EQUIPMENT PAGE

Display equipment repository in a searchable/filterable table.

Columns:

Equipment Name
Equipment Code
Type
Voltage
Current Capacity
Rating Records
Updated At
Actions

Actions:

View
Edit
Export
Delete

Buttons:

"+ Add Equipment"

"Import Excel"

"Export Template"

# 25. CALCULATION HISTORY

Create a page where users can see previous facility calculations.

Columns:

Facility
Calculation Date
Equipment Count
Status
Actions

Opening a calculation should display its historical results.

Historical calculations must not change simply because an equipment record is later edited.

Therefore consider creating calculation snapshots.

At minimum, store enough information with each calculation result so previous results remain historically accurate.

# 26. REPORTS

Allow exporting:

* Facility rating table
* Facility equipment list
* Scenario comparison
* Calculation results

Export formats:

* Excel
* CSV

If practical, structure the code so PDF reporting can be added later, but PDF is not required for the first implementation.

# 27. DATABASE ARCHITECTURE

Suggested entities:

Equipment

EquipmentRating

Facility

FacilityEquipment

FacilityCalculation

FacilityCalculationResult

ReplacementScenario

ReplacementScenarioResult

Optionally:

EquipmentSnapshot

CalculationEquipmentSnapshot

Create appropriate relationships and indexes.

Use migrations if practical.

For the prototype, automatic SQLite database initialization is acceptable.

# 28. PROJECT STRUCTURE

Use a professional modular structure similar to:

facility_rating_app/

```
main.py

config/
    settings.py
    constants.py

database/
    database.py
    models.py
    repositories/

models/
    equipment.py
    facility.py
    calculation.py
    scenario.py

services/
    equipment_service.py
    facility_service.py
    rating_engine.py
    calculation_service.py
    scenario_service.py
    import_service.py
    export_service.py
    insight_service.py

gui/
    main_window.py

    pages/
        dashboard_page.py
        facilities_page.py
        facility_detail_page.py
        equipment_page.py
        calculations_page.py
        scenarios_page.py
        reports_page.py
        settings_page.py

    dialogs/
        equipment_dialog.py
        facility_dialog.py
        import_dialog.py
        replacement_dialog.py

    widgets/
        metric_card.py
        rating_chart.py
        equipment_selector.py

tests/
    test_rating_engine.py
    test_scenario_service.py
    test_import_service.py

resources/

requirements.txt

README.md
```

You can modify this structure if there is a strong architectural reason, but preserve separation of concerns.

# 29. RATING ENGINE TESTS

The rating engine is the most important part of the application.

Write strong automated tests.

Example:

Equipment A at 130 Normal = 1500
Equipment B at 130 Normal = 1200
Equipment C at 130 Normal = 1800

Expected:

Facility Rating = 1200
Limiting Equipment = Equipment B

Also test:

* different limiter at another temperature
* different limiter for LTE
* missing rating
* identical minimum values
* facility with one equipment
* facility with no equipment
* negative temperatures
* scenario replacement
* scenario with no rating improvement

# 30. TIE HANDLING

If two equipment items have exactly the same minimum value, do not arbitrarily hide one.

Return both as co-limiting equipment.

Example:

rating = 1200

limiting_equipment = [
"BUS-01",
"DS-04"
]

The GUI should display:

BUS-01, DS-04

# 31. UNITS

Clearly display engineering units.

For example:

Temperature: °F

Ratings: A or other applicable unit

Voltage: kV

Current Capacity: A

Do not mix units silently.

If rating units need to support multiple possibilities later, structure the model so a rating unit can eventually be stored.

# 32. VALIDATION

Validate:

* duplicate equipment codes
* empty facility names
* facilities with zero equipment
* duplicate ratings
* invalid temperatures
* non-numeric rating values
* negative rating values where invalid
* missing Excel columns
* duplicate equipment assignment
* replacement equipment same as existing equipment
* database errors
* malformed files

Errors must be displayed using understandable GUI messages rather than raw stack traces.

Log detailed errors for debugging.

# 33. USER EXPERIENCE

Important UX requirements:

* Do not freeze the GUI while importing larger Excel files.
* Show loading/progress indicators for long operations.
* Confirm destructive actions.
* Preserve form values if validation fails.
* Show success messages after imports and saves.
* Use searchable equipment selectors.
* Facility creation should allow selecting many equipment records efficiently.
* Equipment forms should not require rating values to be entered one tiny dialog at a time.

For manual rating entry, provide an editable grid/table.

# 34. DEMO DATA

Create seed/demo data so the application can be demonstrated immediately.

Create at least:

3 facilities

and approximately:

12–20 equipment records

including:

* breakers
* buses
* switches
* conductors
* CTs

Generate realistic-looking dummy ratings, but clearly mark the seed data as DEMO / NON-ENGINEERING DATA.

Do not imply dummy values are valid engineering ratings.

# 35. SECURITY / ENGINEERING DISCLAIMER

This is initially a prototype.

Add a visible footer or About notice:

"Prototype engineering analysis tool. Results must be independently verified before operational use."

Do not pretend the software is certified or approved for operational grid decisions.

# 36. IMPLEMENTATION ORDER

Do not attempt everything chaotically.

Implement in phases.

PHASE 1

* Project setup
* Database
* Equipment model
* Facility model
* RatingEngine
* Unit tests

PHASE 2

* Main PySide6 window
* Sidebar navigation
* Equipment repository GUI
* Facility creation GUI

PHASE 3

* Facility calculation workflow
* Facility detail dashboard
* Rating tables
* Charts

PHASE 4

* Excel import/export
* Validation
* Missing-equipment workflow

PHASE 5

* Replacement scenarios
* Before/after comparison
* Scenario insights

PHASE 6

* Calculation history
* Reporting
* UI polish
* Additional tests

After each phase, ensure the application still runs.

# 37. CODING EXPECTATIONS

Use:

* type hints
* docstrings where useful
* service classes for business logic
* repository/database abstraction
* clean naming
* constants/enums instead of magic strings
* reusable Qt widgets
* dependency injection where useful but do not over-engineer
* proper exception handling
* logging

Avoid:

* global mutable state
* business logic directly inside GUI event handlers
* giant classes
* giant Python files
* hardcoded file paths
* hardcoded demo-only assumptions
* tightly coupling calculations to Qt

RatingEngine must be usable independently of the GUI.

For example, this should conceptually be possible:

engine = RatingEngine()

results = engine.calculate(equipment_list)

without opening Qt.

# 38. README

Create a README containing:

* Application purpose
* Architecture overview
* Requirements
* Installation instructions
* Virtual environment setup
* How to run
* How to run tests
* Database information
* Excel import format
* Demo workflow

Example setup:

python -m venv .venv

Activate the environment.

Install:

pip install -r requirements.txt

Run:

python main.py

Tests:

pytest

# 39. EXPECTED DEMO WORKFLOW

The completed prototype should support this exact demonstration:

1. Launch application.
2. Open Equipment.
3. View existing equipment.
4. Import or create a new breaker.
5. Open Facilities.
6. Create:
   "Line 1764 XY"
7. Enter substation:
   "YZ Substation"
8. Select several equipment records.
9. Save.
10. Calculate facility rating.
11. Show dashboard.
12. Show the rating profile chart.
13. Show detailed facility rating table.
14. Identify limiting equipment.
15. Open Replacement Scenario.
16. Select an existing 2000A breaker.
17. Replace it with a 4000A breaker.
18. Recalculate.
19. Show before/after comparison.
20. Show whether the facility rating improved.
21. Show the new limiting equipment.
22. Optionally apply replacement.
23. Export the result to Excel.

# 40. IMPORTANT DOMAIN RULE

The primary engineering rule for the prototype is:

For every temperature T and operating condition C:

# FacilityRating(T, C)

MIN(
Equipment1Rating(T, C),
Equipment2Rating(T, C),
...
EquipmentNRating(T, C)
)

# LimitingEquipment(T, C)

equipment whose rating equals FacilityRating(T, C)

If multiple equipment have the same minimum value, return all of them.

This calculation rule must be thoroughly tested and must not be duplicated independently across different GUI screens.

All GUI screens must call the same RatingEngine/service.

# 41. WHAT NOT TO BUILD YET

Do NOT attempt these features in the first version:

* Automatic interpretation of electrical one-line diagrams
* Computer vision
* AI identification of facility boundaries
* Direct integration with proprietary utility databases
* Automatic derivation of IEEE equipment-rating formulas unless formulas are explicitly provided
* Cloud deployment
* Multi-user authentication
* Complex permissions
* Real-time collaboration

The first version should work from equipment rating data that has already been supplied/imported.

However, structure the application so advanced calculations and external integrations can be added later.

# 42. IMPORTANT FORMULA LIMITATION

Do not invent IEEE formulas.

The current prototype is primarily expected to consume equipment rating values that are provided through imported data or manual entry.

Where equipment-specific engineering formulas are not explicitly supplied, do not guess or generate them.

Create extension points/interfaces so formula-based equipment rating calculators can be implemented later.

For example:

BaseEquipmentRatingCalculator

BreakerRatingCalculator

ConductorRatingCalculator

BusRatingCalculator

But initially the system may use imported rating matrices.

# 43. FIRST TASK

Before writing large amounts of GUI code:

1. Create the project architecture.
2. Implement the SQLAlchemy models.
3. Implement RatingEngine.
4. Implement unit tests for RatingEngine.
5. Create database initialization.
6. Seed demo data.
7. Verify tests pass.

Then proceed to the PySide6 GUI.

At each major implementation stage:

* show the files created
* briefly explain architectural decisions
* run relevant tests
* fix errors before moving forward

Do not replace working architecture with shortcuts simply to finish faster.

The result should be a clean, maintainable, functional Python desktop engineering prototype.
