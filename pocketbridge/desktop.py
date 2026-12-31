import sqlite3

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QPushButton, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from .desktop_style import Backdrop, QRCanvas, app_mark, glyph, icon
from .network import local_ipv4
from .server import ConnectionServer
from .settings import Settings
from .tls import identity


def label(value: str, style: str = "") -> QLabel:
    widget = QLabel(value)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(style)
    return widget


def button(value: str, style: str = "", symbol: str = "") -> QPushButton:
    widget = QPushButton(value)
    widget.setObjectName(style)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if symbol:
        widget.setIcon(icon(symbol, 15))
        widget.setIconSize(QSize(15, 15))
    return widget


def pane(style: str, margin: int, spacing: int, *, horizontal: bool = False):
    frame = QFrame()
    frame.setObjectName(style)
    layout = QHBoxLayout(frame) if horizontal else QVBoxLayout(frame)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return frame, layout


def pictogram(symbol: str, extent: int = 40) -> QFrame:
    tile, layout = pane("iconTile", 0, 0)
    tile.setFixedSize(extent, extent)
    picture = QLabel()
    picture.setPixmap(glyph(symbol, 21, scale=tile.devicePixelRatioF()))
    layout.addWidget(picture, alignment=Qt.AlignmentFlag.AlignCenter)
    return tile


def pill_tone(widget: QLabel, tone: str) -> None:
    if widget.property("tone") != tone:
        widget.setProperty("tone", tone)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.server = ConnectionServer()
        self.address = local_ipv4()
        self.bound_address = None
        self.want_server = False
        self.resume_control = True
        self.switching = False
        self.notice = ""
        self.fingerprint = ""
        self.closing = False
        self._qr_url = None
        self._device_snapshot = None
        self._view = None
        self.setWindowTitle("PocketBridge")
        self.setMinimumSize(760, 530)
        self.resize(1000, 716)
        app_icon = QIcon()
        for size in (24, 48, 96, 256):
            app_icon.addPixmap(app_mark(size))
        self.setWindowIcon(app_icon)
        self._build()

        self.poll = QTimer(self, interval=160)
        self.poll.timeout.connect(self.render)
        self.poll.start()
        self.network_poll = QTimer(self, interval=3000)
        self.network_poll.timeout.connect(self.scan_network)
        self.network_poll.start()
        self.copy_timer = QTimer(self, interval=1700, singleShot=True)
        self.copy_timer.timeout.connect(lambda: self.copy_button.setText("Copy"))
        self.render()

    def _build(self) -> None:
        background = Backdrop()
        self.setCentralWidget(background)
        frame = QVBoxLayout(background)
        frame.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        frame.addWidget(scroll)
        body = QWidget(objectName="content")
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(33, 25, 33, 16)
        layout.setSpacing(0)

        header = QHBoxLayout()
        header.setSpacing(10)
        mark = QLabel()
        scale = self.devicePixelRatioF()
        logo = app_mark(round(40 * scale))
        logo.setDevicePixelRatio(scale)
        mark.setPixmap(logo)
        header.addWidget(mark)
        header.addWidget(label("PocketBridge", "brand"))
        header.addStretch()
        self.network_badge = label("Local Wi-Fi", "pill")
        header.addWidget(self.network_badge, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.settings_button = button("Settings", symbol="settings")
        self.settings_button.clicked.connect(self.edit_settings)
        header.addWidget(self.settings_button)
        layout.addLayout(header)
        layout.addSpacing(15)
        rule = QFrame(objectName="rule")
        rule.setFixedHeight(1)
        layout.addWidget(rule)
        layout.addSpacing(17)
        layout.addWidget(label("Connect your phone", "hero"))
        layout.addSpacing(3)
        layout.addWidget(label("Pair a phone on the same Wi-Fi network as this laptop.", "subtitle"))
        layout.addSpacing(20)

        cards = QHBoxLayout()
        cards.setSpacing(15)
        cards.addWidget(self._pairing_card(), 11)
        right = QVBoxLayout()
        right.setSpacing(13)
        right.addWidget(self._server_card())
        right.addWidget(self._devices_card(), 1)
        cards.addLayout(right, 10)
        layout.addLayout(cards, 1)
        layout.addSpacing(14)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        wifi = QLabel()
        wifi.setPixmap(glyph("wifi", 15, "#be9eea", scale))
        footer.addWidget(wifi)
        footer.addWidget(label("Keep PocketBridge open while your phone is connected.", "small"))
        footer.addStretch()
        layout.addLayout(footer)

    def _pairing_card(self) -> QFrame:
        card, layout = pane("card", 19, 5)
        layout.addWidget(label("Pair a device", "title"))
        layout.addWidget(label("Scan with your phone’s camera, then enter the code.", "muted"))
        self.qr = QRCanvas()
        layout.addStretch(1)
        layout.addSpacing(10)
        layout.addWidget(self.qr, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(10)
        layout.addStretch(1)

        code_row = QHBoxLayout()
        code_row.setSpacing(7)
        heading = QVBoxLayout()
        heading.setSpacing(3)
        heading.addWidget(label("Pairing code", "caption"))
        self.code_hint = label("Available when online", "small")
        heading.addWidget(self.code_hint)
        code_row.addLayout(heading, 1)
        digits = QHBoxLayout()
        digits.setSpacing(4)
        self.digits = []
        for index in range(6):
            if index == 3:
                digits.addSpacing(4)
            digit = label("·", "digit")
            digit.setAlignment(Qt.AlignmentFlag.AlignCenter)
            digit.setFixedSize(25, 33)
            digits.addWidget(digit)
            self.digits.append(digit)
        code_row.addLayout(digits)
        self.new_code = button("", "square", "refresh")
        self.new_code.setFixedSize(33, 33)
        self.new_code.setAccessibleName("Generate a new pairing code")
        self.new_code.setToolTip("Generate a new pairing code")
        self.new_code.clicked.connect(self.server.refresh_code)
        code_row.addWidget(self.new_code)
        layout.addLayout(code_row)
        layout.addSpacing(7)
        layout.addWidget(label("Connection URL", "caption"))
        url_bar, url_layout = pane("inset", 5, 6, horizontal=True)
        url_layout.setContentsMargins(10, 4, 4, 4)
        self.url = label("Available when online", "url")
        self.url.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        url_layout.addWidget(self.url, 1)
        self.copy_button = button("Copy", symbol="copy")
        self.copy_button.setFixedWidth(85)
        self.copy_button.clicked.connect(self.copy_url)
        url_layout.addWidget(self.copy_button)
        layout.addWidget(url_bar)
        return card

    def _server_card(self) -> QFrame:
        card, layout = pane("card", 19, 10)
        header = QHBoxLayout()
        header.setSpacing(10)
        header.addWidget(pictogram("server"))
        description = QVBoxLayout()
        description.setSpacing(2)
        description.addWidget(label("Connection server", "title"))
        description.addWidget(label("Manage access from this laptop.", "small"))
        header.addLayout(description, 1)
        self.server_badge = label("●  Offline", "pill")
        header.addWidget(self.server_badge, alignment=Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(header)

        address_row, row = pane("inset", 8, 6, horizontal=True)
        row.addWidget(label("Local IP address", "small"))
        row.addStretch()
        self.ip = label("—", "url")
        self.ip.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.ip)
        layout.addWidget(address_row)
        self.toggle = button("Start server", "primary")
        self.toggle.setMinimumHeight(41)
        self.toggle.clicked.connect(self.toggle_server)
        layout.addWidget(self.toggle)
        controls = QHBoxLayout()
        self.control_button = button("Revoke phone control")
        self.control_button.clicked.connect(lambda: self.server.grant_control(not self.server.control))
        controls.addWidget(self.control_button, 1)
        self.certificate_button = button("Certificate")
        self.certificate_button.clicked.connect(self.show_certificate)
        controls.addWidget(self.certificate_button)
        layout.addLayout(controls)
        self.error = label("", "error")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        return card

    def _devices_card(self) -> QFrame:
        card, layout = pane("card", 19, 9)
        header = QHBoxLayout()
        header.addWidget(label("Connected devices", "title"), 1)
        self.device_count = label("0 online", "pill")
        header.addWidget(self.device_count)
        layout.addLayout(header)

        self.device_stack = QStackedWidget()
        empty, empty_layout = pane("empty", 10, 4)
        empty_layout.addStretch()
        empty_layout.addWidget(pictogram("phone", 36), alignment=Qt.AlignmentFlag.AlignHCenter)
        no_devices = label("No paired devices", "name")
        empty_layout.addWidget(no_devices, alignment=Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addWidget(label("Paired devices will appear here.", "small"), alignment=Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch()
        self.device_stack.addWidget(empty)

        scroll = QScrollArea(widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        device_list = QWidget(objectName="deviceList")
        self.device_rows = QVBoxLayout(device_list)
        self.device_rows.setContentsMargins(0, 0, 4, 0)
        self.device_rows.setSpacing(6)
        self.device_rows.addStretch()
        scroll.setWidget(device_list)
        self.device_stack.addWidget(scroll)
        self.device_stack.setMinimumHeight(114)
        layout.addWidget(self.device_stack, 1)
        return card

    def _render_devices(self, devices) -> None:
        while self.device_rows.count() > 1:
            self.device_rows.takeAt(0).widget().deleteLater()
        for device in sorted(devices, key=lambda entry: not entry.online):
            row, layout = pane("inset", 7, 7, horizontal=True)
            layout.addWidget(pictogram("phone", 33))
            details = QVBoxLayout()
            details.setSpacing(1)
            details.addWidget(label(device.name, "name"))
            connection = "Online" if device.online else "Offline"
            details.addWidget(label(f"{connection}  ·  {device.address}", "small"))
            layout.addLayout(details, 1)
            disconnect = button("Disconnect")
            disconnect.setAccessibleName(f"Disconnect {device.name} at {device.address}")
            disconnect.clicked.connect(lambda _checked=False, device_id=device.id: self.server.disconnect(device_id))
            layout.addWidget(disconnect)
            self.device_rows.insertWidget(self.device_rows.count() - 1, row)
        count = sum(device.online for device in devices)
        self.device_count.setText(f"{count} online")
        pill_tone(self.device_count, "online" if count else "neutral")
        self.device_stack.setCurrentIndex(int(bool(devices)))

    def render(self) -> None:
        state = self.server.status
        running = state == "running"
        url = self.server.url if running else ""
        code = self.server.code
        devices = self.server.devices
        message = self.notice or self.server.error
        control = self.server.control
        view = (state, url, code, devices, self.address, message, control, self.want_server)
        if view == self._view:
            return
        self._view = view
        if url != self._qr_url:
            self._qr_url = url
            self.qr.set_url(url)
        if devices != self._device_snapshot:
            self._device_snapshot = devices
            self._render_devices(devices)
        if self.closing and state == "stopped":
            self.close()
            return

        self.network_badge.setText("●  Local network" if self.address else "●  Network unavailable")
        pill_tone(self.network_badge, "" if self.address else "pending")
        names = {"stopped": "Offline", "starting": "Starting", "running": "Online", "stopping": "Stopping"}
        self.server_badge.setText(f"●  {names[state]}")
        pill_tone(self.server_badge, "online" if running else "neutral" if state == "stopped" else "pending")
        self.ip.setText(self.address or "Unavailable")
        self.url.setText(url or "Available when online")
        self.toggle.setText("Stop automatic reconnect" if self.want_server and state != "running" else {"stopped": "Start server", "starting": "Starting…", "running": "Stop server", "stopping": "Stopping…"}[state])
        self.toggle.setEnabled(self.want_server or (state == "stopped" and bool(self.address)))
        self.settings_button.setEnabled(state == "stopped")
        self.settings_button.setToolTip("Change the server port" if state == "stopped" else "Stop the server to change its port")
        self.copy_button.setEnabled(running)
        self.new_code.setEnabled(running)
        self.control_button.setEnabled(running)
        self.control_button.setText("Resume phone control" if running and not control else "Revoke phone control")
        self.certificate_button.setEnabled(running)
        self.code_hint.setText("Refreshes every 10 min" if code else "Available when online")
        for widget, digit in zip(self.digits, code or "······"):
            widget.setText(digit)
        self.error.setText(message or ("Connect this laptop to a local network to start." if not self.address else ""))
        self.error.setVisible(bool(self.error.text()))

    def scan_network(self) -> None:
        self.address = local_ipv4()
        state = self.server.status
        if self.want_server and not self.closing:
            if state in ("running", "starting") and self.address != self.bound_address:
                if state == "running":
                    self.resume_control = self.server.control
                self.switching = True
                self.notice = "Network changed. Reconnecting automatically…"
                self.server.stop()
            elif state == "stopped":
                if self.address:
                    self.start_current_network()
                else:
                    self.notice = "Waiting for a local network. Reconnecting automatically…"
            elif state == "running" and self.switching:
                self.switching = False
                self.notice = ""
        self.render()

    def toggle_server(self) -> None:
        if self.want_server:
            self.want_server = False
            self.switching = False
            self.notice = ""
            self.server.stop()
        elif self.server.status == "stopped":
            self.want_server = True
            self.resume_control = True
            self.scan_network()
        self.render()

    def start_current_network(self) -> None:
        if self.address and self.want_server and not self.closing:
            self.notice = ""
            try:
                certificate, self.fingerprint = identity(self.settings.path.parent, self.address)
                self.server.start(self.address, self.settings.port, certificate, database=self.settings.path, control_enabled=self.resume_control)
                self.bound_address = self.address
            except OSError as error:
                if getattr(error, "winerror", None) in (10013, 10048) or error.errno in (13, 48, 98):
                    self.notice = "This port is unavailable. Choose a different port in Settings."
                else:
                    self.notice = f"Couldn’t open the local address. {error.strerror or error}"
            except (ValueError, sqlite3.Error) as error:
                self.notice = f"Couldn’t start the server. {error}"
        self.render()

    def copy_url(self) -> None:
        if self.server.status == "running":
            QApplication.clipboard().setText(self.server.url)
            self.copy_button.setText("Copied")
            self.copy_timer.start()

    def show_certificate(self) -> None:
        dialog = QMessageBox(self)
        dialog.setWindowTitle("PocketBridge certificate")
        dialog.setText("Compare this SHA-256 fingerprint with the certificate shown by your phone’s browser.")
        dialog.setInformativeText(self.fingerprint.replace(":", " "))
        dialog.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        dialog.exec()

    def edit_settings(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("PocketBridge Settings")
        dialog.setMinimumWidth(360)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)
        layout.addWidget(label("Connection settings", "title"))
        port_label = label("Server port", "caption")
        layout.addWidget(port_label)
        port = QSpinBox()
        port.setAccessibleName("Server port")
        port_label.setBuddy(port)
        port.setRange(1024, 65535)
        port.setValue(self.settings.port)
        layout.addWidget(port)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        layout.addWidget(actions)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.settings.port = port.value()
            except sqlite3.Error as error:
                QMessageBox.warning(self, "Couldn’t save settings", str(error))

    def closeEvent(self, event):
        self.want_server = False
        self.network_poll.stop()
        if self.server.status != "stopped":
            self.closing = True
            self.server.stop()
            event.ignore()
        else:
            event.accept()
