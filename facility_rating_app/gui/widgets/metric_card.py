from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class MetricCard(QFrame):
    def __init__(self, title: str, parent=None) -> None:
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet("MetricCard { background: white; border: 1px solid #dde3e9; border-radius: 5px; }")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(title))
        self.value = QLabel("Not calculated")
        self.value.setStyleSheet("font-size: 21px; font-weight: 600; color: #18344a;")
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.value)
        layout.addWidget(self.detail)
        self.setMinimumHeight(110)
