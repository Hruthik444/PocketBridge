import sqlite3
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QMessageBox

from pocketbridge.desktop import MainWindow
from pocketbridge.desktop_style import STYLE
from pocketbridge.settings import Settings


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("PocketBridge")
    # Respect Windows appearance unless the user chooses a theme in Settings.
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(STYLE)
    try:
        window = MainWindow(Settings())
    except (OSError, sqlite3.Error) as error:
        QMessageBox.critical(None, "PocketBridge couldn’t open", str(error))
        return 1
    window.show()
    window.toggle_server()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
