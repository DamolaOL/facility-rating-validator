"""Qt chart rendering only; aggregation and engineering calculations remain Qt-free."""
from math import ceil, floor, log10
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis, QHorizontalBarSeries, QBarSet, QBarCategoryAxis
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen
from facility_rating_app.models.calculation import CalculationRun
from facility_rating_app.services.dashboard_service import profile_segments, limiting_distribution


class RatingChart(QChartView):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setMinimumHeight(310)

    def replace(self, chart: QChart) -> None:
        previous = self.chart()
        self.setChart(chart)
        previous.deleteLater()

    def show_profile(self, run: CalculationRun) -> None:
        chart = QChart()
        chart.setTitle("Facility rating profile")
        chart.legend().setAlignment(Qt.AlignmentFlag.AlignBottom)
        x_axis, y_axis = QValueAxis(), QValueAxis()
        x_axis.setTitleText("Temperature (°F)")
        y_axis.setTitleText(f"Rating ({run.results[0].rating_unit})")
        temperatures = list(map(float, run.temperatures))
        low, high = min(temperatures), max(temperatures)
        x_axis.setRange(low - 1 if low == high else low, high + 1 if low == high else high)
        values = [float(r.facility_rating) for r in run.results if r.facility_rating is not None]
        maximum = max(values, default=0)
        y_axis.setRange(0, maximum * 1.1 if maximum > 0 else 1)
        x_axis.applyNiceNumbers()
        y_axis.applyNiceNumbers()
        chart.addAxis(x_axis, Qt.AlignmentFlag.AlignBottom)
        chart.addAxis(y_axis, Qt.AlignmentFlag.AlignLeft)
        colors = ["#2267a0", "#2b8656", "#b76a0b", "#854a9b"]
        for index, (condition, segments) in enumerate(profile_segments(run).items()):
            for segment_index, segment in enumerate(segments or [[]]):
                series = QLineSeries()
                series.setName(condition.replace("_", " "))
                series.setPen(QPen(QColor(colors[index % len(colors)]), 2))
                series.setPointsVisible(True)
                for temperature, rating in segment:
                    series.append(float(temperature), float(rating))
                chart.addSeries(series)
                series.attachAxis(x_axis)
                series.attachAxis(y_axis)
                if segment_index:
                    for marker in chart.legend().markers(series):
                        marker.setVisible(False)
        if not values:
            chart.setTitle("Facility rating profile — no complete points")
        self.replace(chart)

    def show_distribution(self, run: CalculationRun) -> None:
        chart = QChart()
        chart.setTitle("Limiting equipment distribution")
        chart.legend().hide()
        counts = list(reversed(limiting_distribution(run)))
        if counts:
            series = QHorizontalBarSeries()
            bars = QBarSet("Complete operating points")
            bars.setColor(QColor("#2267a0"))
            bars.append([count for _, count in counts])
            series.append(bars)
            series.setLabelsVisible(True)
            chart.addSeries(series)
            categories, axis = QBarCategoryAxis(), QValueAxis()
            categories.append([name for name, _ in counts])
            maximum = max(count for _, count in counts)
            target = max(1, maximum / 5)
            magnitude = 10 ** floor(log10(target))
            step = next(factor * magnitude for factor in (1, 2, 5, 10) if factor * magnitude >= target)
            axis.setRange(0, ceil(maximum / step) * step)
            axis.setTickType(QValueAxis.TickType.TicksDynamic)
            axis.setTickAnchor(0)
            axis.setTickInterval(step)
            axis.setLabelFormat("%.0f")
            axis.setTitleText("Complete operating points")
            chart.addAxis(categories, Qt.AlignmentFlag.AlignLeft)
            chart.addAxis(axis, Qt.AlignmentFlag.AlignBottom)
            series.attachAxis(categories)
            series.attachAxis(axis)
        else:
            chart.setTitle("Limiting equipment — no complete points")
        self.setMinimumHeight(max(310, 26 * len(counts) + 110))
        self.replace(chart)
