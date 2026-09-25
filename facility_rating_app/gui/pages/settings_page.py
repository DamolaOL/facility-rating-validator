from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QFormLayout, QLabel, QComboBox, QLineEdit, QPushButton, QFileDialog, QMessageBox
from facility_rating_app.config.constants import DEFAULT_TEMPERATURES
from facility_rating_app.services.preferences_service import Preferences, PreferencesService


class SettingsPage(QWidget):
    saved = Signal(object)

    def __init__(self, service: PreferencesService, parent=None) -> None:
        super().__init__(parent)
        self.service = service
        layout = QVBoxLayout(self)
        title = QLabel('Desktop settings')
        title.setObjectName('pageTitle')
        layout.addWidget(title)
        form = QFormLayout()
        self.temperature, self.log_level = QComboBox(), QComboBox()
        self.temperature.addItems([str(t) for t in DEFAULT_TEMPERATURES])
        self.log_level.addItems(['DEBUG', 'INFO', 'WARNING', 'ERROR'])
        self.directory = QLineEdit()
        form.addRow('Default reference temperature °F', self.temperature)
        form.addRow('Default export directory', self.directory)
        browse = QPushButton('Choose export directory…')
        browse.clicked.connect(self.browse)
        form.addRow('', browse)
        form.addRow('Diagnostic logging level', self.log_level)
        layout.addLayout(form)
        layout.addWidget(QLabel('These preferences do not change engineering units, supplied matrices, or saved history.'))
        layout.addWidget(QLabel(f'Settings file: {service.path}'))
        save, reset = QPushButton('Save settings'), QPushButton('Restore defaults…')
        save.clicked.connect(self.save)
        reset.clicked.connect(self.reset)
        layout.addWidget(save)
        layout.addWidget(reset)
        self.message = QLabel(service.load_error)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        layout.addStretch()
        self.load(service.current)

    def load(self, value: Preferences) -> None:
        self.temperature.setCurrentText(value.reference_temperature)
        self.directory.setText(value.export_directory)
        self.log_level.setCurrentText(value.log_level)

    def browse(self) -> None:
        value = QFileDialog.getExistingDirectory(self, 'Default export directory', self.directory.text())
        if value:
            self.directory.setText(value)

    def save(self) -> None:
        value = Preferences(self.temperature.currentText(), self.directory.text().strip(), self.log_level.currentText())
        try:
            self.service.save(value)
        except (ValueError, OSError) as exc:
            self.message.setText(f'Settings were not saved: {exc}')
            return
        self.load(self.service.current)
        self.saved.emit(self.service.current)
        self.message.setText('Settings saved. Engineering data and history are unchanged.')

    def reset(self) -> None:
        if QMessageBox.question(self, 'Restore defaults', 'Replace your desktop preferences with defaults?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.load(Preferences())
            self.save()
