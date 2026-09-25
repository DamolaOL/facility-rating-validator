from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class DashboardPage(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        title = QLabel("Facility Rating Validator")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        intro = QLabel("Manage equipment and facilities from the sidebar.\n\n"
                       "Open Calculations for facility ratings, Scenarios to compare replacements, and History to reopen immutable snapshots.\n\n"
                       "Reports exports saved ratings, equipment lists, and scenario comparisons to Excel or CSV. Settings controls desktop preferences.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addStretch()
