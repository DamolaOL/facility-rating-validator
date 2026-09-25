"""Render saved comparison points with explicit gaps for missing values."""
from PySide6.QtCore import Qt, QMargins
from PySide6.QtCharts import QChart, QLineSeries, QValueAxis
from PySide6.QtGui import QColor, QPen
from facility_rating_app.models.scenario import Scenario
from facility_rating_app.gui.widgets.rating_chart import RatingChart


class ScenarioChart(RatingChart):
    def show_scenario(self, scenario: Scenario, condition: str) -> None:
        chart = QChart()
        chart.setMargins(QMargins(6, 6, 6, 6))
        chart.setTitle(f"Before / after — {condition} (gaps indicate missing ratings)")
        x, y = QValueAxis(), QValueAxis()
        temps = [float(t) for t in scenario.temperatures]
        x.setRange(min(temps) - 1 if min(temps) == max(temps) else min(temps),
                   max(temps) + 1 if min(temps) == max(temps) else max(temps))
        x.setLabelFormat("%g")
        y.setLabelFormat("%g")
        x.setTitleText("Temperature (°F)")
        y.setTitleText(f"Rating ({scenario.points[0].current.rating_unit})")
        chart.addAxis(x, Qt.AlignmentFlag.AlignBottom)
        chart.addAxis(y, Qt.AlignmentFlag.AlignLeft)
        maximum = 0
        for attribute, color in (("current", "#2267a0"), ("proposed", "#2b8656")):
            series = None
            first = True
            for point in sorted(scenario.points, key=lambda p: p.current.temperature_f):
                result = getattr(point, attribute)
                if result.condition != condition:
                    continue
                if result.facility_rating is None:
                    series = None
                    continue
                if series is None:
                    series = QLineSeries()
                    series.setName(attribute.title())
                    series.setPen(QPen(QColor(color), 2))
                    series.setPointsVisible(True)
                    chart.addSeries(series)
                    series.attachAxis(x)
                    series.attachAxis(y)
                    if not first:
                        for marker in chart.legend().markers(series):
                            marker.setVisible(False)
                    first = False
                value = float(result.facility_rating)
                maximum = max(maximum, value)
                series.append(float(result.temperature_f), value)
        y.setRange(0, maximum * 1.1 if maximum else 1)
        self.replace(chart)
