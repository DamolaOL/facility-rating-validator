from decimal import Decimal

import pytest
from PySide6.QtCore import Qt

from facility_rating_app.database.database import create_sqlite_engine, initialize_database, session_factory
from facility_rating_app.gui.main_window import MainWindow
from facility_rating_app.models.catalog import EquipmentData, FacilityData
from facility_rating_app.models.rating import RatingValue
from facility_rating_app.services.equipment_service import EquipmentService
from facility_rating_app.services.facility_service import FacilityService
from facility_rating_app.services.interconnection_service import rating_at, required_mva


def test_required_mva_inputs():
    assert required_mva(data_center_mw=250, other_load_mw=10, existing_mw=80) == Decimal(340) / Decimal(".98")
    assert required_mva(maximum_mw=400) == Decimal(400) / Decimal(".98")
    assert required_mva(planner_mva="233.5") == Decimal("233.5")
    with pytest.raises(ValueError, match="Power factor"):
        required_mva(maximum_mw=400, power_factor=0)


def test_interconnection_navigation_and_screening(tmp_path):
    engine = create_sqlite_engine(tmp_path / "interconnection.sqlite3")
    initialize_database(engine)
    factory = session_factory(engine)
    equipment = EquipmentService(factory)
    facilities = FacilityService(factory)

    def save(name, normal, short_term, *, voltage=230, unit="MVA", kind="Breaker"):
        ratings = tuple(
            RatingValue(Decimal(95), condition, Decimal(value))
            for condition, value in (("NORMAL", normal), ("STE", short_term))
            if value is not None
        )
        return equipment.save(EquipmentData(name, kind, voltage=Decimal(voltage), ratings=ratings, rating_unit=unit))

    breaker = save("Installed breaker", 350, 200)
    missing = save("Missing short-term", 360, None)
    amps = save("Amp-rated breaker", 1000, 585, unit="A")
    save("Catalog match", 370, "233.5")
    save("Wrong voltage", 370, 245, voltage=138)
    save("Wrong type", 370, 245, kind="Relay")
    save("Normal only", 500, None)
    facilities.save(FacilityData("Facility A", equipment_ids=(breaker, missing)))
    facilities.save(FacilityData("Facility B", equipment_ids=(amps,)))

    window = MainWindow(equipment, facilities)
    window.sidebar.setCurrentRow(window.sidebar.count() - 1)
    page = window.interconnection_page
    assert window.pages.currentWidget() is page
    for index in range(page.facility_list.count()):
        page.facility_list.item(index).setCheckState(Qt.CheckState.Checked)
    page.data_center.setText("250")
    page.existing_load.setText("90")
    page.run_button.click()
    assert "346.9387755 MVA" in page.message.text()
    assert page.results.rowCount() == 3
    assert all(row.status == "Meets requirement" for row in page.rows)

    page.mode.setCurrentIndex(2)
    page.planner_value.setText("233.5")
    page.condition.setCurrentIndex(page.condition.findData("STE"))
    page.run_button.click()
    assert "2 below requirement · 1 ratings unavailable" in page.message.text()
    rows = {row.equipment.id: row for row in page.rows}
    assert rows[missing].rating_mva is None
    assert rows[amps].rating_mva < Decimal("233.5")
    assert [item.name for item, _ in rows[breaker].replacements] == ["Catalog match"]
    assert page.replacements.count() == 1

    page.temperature.setValue(100)
    assert page.results.rowCount() == 0
    page.run_button.click()
    assert "3 ratings unavailable" in page.message.text()
    engine.dispose()



def test_guide_ratings_select_the_requested_temperature_and_period():
    item = EquipmentData("Guide breaker", "Breaker", rating_unit="MVA", matrix_profile="guide", ratings=(
        RatingValue(Decimal(95), "NORMAL_DAY", Decimal(220)),
        RatingValue(Decimal(95), "STE_30M_DAY", Decimal(250)),
        RatingValue(Decimal(95), "STE_30M_NIGHT", Decimal(280)),
    ))
    assert rating_at(item, Decimal(95), "NORMAL") == Decimal(220)
    assert rating_at(item, Decimal(95), "STE_30M_DAY") == Decimal(250)
    assert rating_at(item, Decimal(95), "STE_30M_NIGHT") == Decimal(280)
    assert rating_at(item, Decimal(100), "STE_30M_DAY") is None
