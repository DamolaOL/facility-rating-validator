"""Consistent, readable light palette independent of the host's appearance mode."""
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


def apply_theme(application: QApplication) -> None:
    application.setStyle("Fusion")
    palette = QPalette()
    for role, color in {
        QPalette.ColorRole.Window: "#f4f6f8",
        QPalette.ColorRole.WindowText: "#233647",
        QPalette.ColorRole.Base: "#ffffff",
        QPalette.ColorRole.AlternateBase: "#f0f4f7",
        QPalette.ColorRole.Text: "#233647",
        QPalette.ColorRole.Button: "#e8edf2",
        QPalette.ColorRole.ButtonText: "#233647",
        QPalette.ColorRole.Highlight: "#c7dced",
        QPalette.ColorRole.HighlightedText: "#12354f",
        QPalette.ColorRole.ToolTipBase: "#ffffff",
        QPalette.ColorRole.ToolTipText: "#233647",
        QPalette.ColorRole.PlaceholderText: "#657789",
    }.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#7c8792"))
    application.setPalette(palette)
