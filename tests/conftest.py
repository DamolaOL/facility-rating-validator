"""Keep Qt objects alive until their widgets and deferred deletes are cleaned up."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import gc
import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="session", autouse=True)
def qt_application():
    # Module-local fixtures reuse this instance instead of destroying QApplication
    # while Python cycles still hold wrappers for windows from an earlier module.
    application = QApplication.instance() or QApplication([])
    yield application
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()


@pytest.fixture(autouse=True)
def dispose_test_windows(qt_application):
    yield
    for widget in QApplication.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qt_application.processEvents()
    gc.collect()
