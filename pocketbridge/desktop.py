import sqlite3

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QMainWindow,
    QMessageBox, QPushButton, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
    QComboBox, QButtonGroup,
)

from .desktop_style import Backdrop, QRCanvas, app_mark, glyph, icon, palette, stylesheet, current_appearance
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
        self.appearance = self._load_appearance()
        self._active_theme = None
        self.setWindowTitle("PocketBridge")
        self.setMinimumSize(700, 520)
        self.resize(1120, 760)
        app_icon = QIcon()
        for size in (24, 48, 96, 256):
            app_icon.addPixmap(app_mark(size))
        self.setWindowIcon(app_icon)
        self._build()
        self._apply_theme()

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
        frame = QHBoxLayout(background)
        frame.setContentsMargins(0, 0, 0, 0)
        frame.setSpacing(0)

        sidebar = QFrame(objectName="sidebar")
        sidebar.setMinimumWidth(166)
        sidebar.setMaximumWidth(218)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(17, 26, 17, 22)
        side.setSpacing(7)
        brand_row = QHBoxLayout()
        self.brand_icon = QLabel()
        brand_row.addWidget(self.brand_icon)
        brand_row.addWidget(label("PocketBridge", "brand"), 1)
        side.addLayout(brand_row)
        side.addSpacing(36)
        side.addWidget(label("WORKSPACE", "eyebrow"))
        side.addSpacing(7)
        self.navigation = QButtonGroup(self)
        self.navigation.setExclusive(True)
        for name, symbol, index in (("Overview", "overview", 0), ("Devices", "phone", 1),
                                     ("Network", "wifi", 2), ("Settings", "settings", 3)):
            nav = button(name, "nav", symbol)
            nav.setCheckable(True)
            nav.setIconSize(QSize(19, 19))
            self.navigation.addButton(nav, index)
            nav.clicked.connect(lambda checked=False, page=index: self._navigate(page))
            side.addWidget(nav)
        self.navigation.button(0).setChecked(True)
        side.addStretch()
        self.network_badge = label("Local Wi-Fi", "pill")
        side.addWidget(self.network_badge)
        side.addWidget(label("PRIVATE BY DESIGN", "eyebrow"))
        side.addWidget(label("A connection on your local Wi-Fi.", "small"))
        frame.addWidget(sidebar)

        self.pages = QStackedWidget()
        self.pages.setObjectName("pages")
        frame.addWidget(self.pages, 1)
        overview, layout = self._page("Overview", "A seamless link between your devices.")
        self.overview_page = overview
        overview_row = QHBoxLayout()
        overview_row.setSpacing(16)
        overview_row.addWidget(self._pairing_card(), 11)
        right = QVBoxLayout()
        right.setSpacing(16)
        right.addWidget(self._server_card())
        right.addWidget(self._devices_card(), 1)
        overview_row.addLayout(right, 10)
        layout.addLayout(overview_row, 1)
        layout.addSpacing(12)
        layout.addWidget(label("Keep PocketBridge open while your phone is connected.", "small"))
        self.pages.addWidget(overview)

        devices, device_layout = self._page("Devices", "Manage devices connected to this laptop.")
        self.devices_detail = self._device_page_card()
        device_layout.addWidget(self.devices_detail)
        device_layout.addStretch()
        self.pages.addWidget(devices)

        network, network_layout = self._page("Network", "Your secure local connection at a glance.")
        network_layout.addWidget(self._network_page_card())
        network_layout.addStretch()
        self.pages.addWidget(network)

        settings, settings_layout = self._page("Settings", "Personalize how PocketBridge looks and works.")
        settings_layout.addWidget(self._settings_page_card())
        settings_layout.addStretch()
        self.pages.addWidget(settings)

    def _page(self, title: str, description: str):
        scroll = QScrollArea(widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget(objectName="content")
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(30, 32, 30, 25)
        layout.setSpacing(12)
        layout.addWidget(label(title, "hero"))
        layout.addWidget(label(description, "subtitle"))
        layout.addSpacing(14)
        return scroll, layout

    def _navigate(self, index: int) -> None:
        self.pages.setCurrentIndex(index)

    def _device_page_card(self) -> QFrame:
        card, layout = pane("card", 22, 12)
        layout.addWidget(label("Connected devices", "title"))
        layout.addWidget(label("Disconnect a device any time to revoke its session.", "muted"))
        self.devices_detail_count = label("0 online", "pill")
        layout.addWidget(self.devices_detail_count, alignment=Qt.AlignmentFlag.AlignLeft)
        self.devices_detail_list = QVBoxLayout()
        self.devices_detail_list.setSpacing(9)
        layout.addLayout(self.devices_detail_list)
        self.devices_empty = label("No paired devices yet. Scan the QR code on Overview to connect.", "small")
        self.devices_empty.setWordWrap(True)
        layout.addWidget(self.devices_empty)
        return card

    def _network_page_card(self) -> QFrame:
        card, layout = pane("card", 22, 13)
        layout.addWidget(label("Connection details", "title"))
        self.network_status = label("Offline", "pill")
        layout.addWidget(self.network_status, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(label("Local IP address", "caption"))
        self.network_ip = label("—", "url")
        self.network_ip.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.network_ip)
        layout.addWidget(label("Secure connection URL", "caption"))
        self.network_url = label("Available when online", "url")
        self.network_url.setWordWrap(True)
        self.network_url.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.network_url)
        copy = button("Copy connection URL", symbol="copy")
        copy.clicked.connect(self.copy_url)
        layout.addWidget(copy, alignment=Qt.AlignmentFlag.AlignLeft)
        self.network_copy = copy
        return card

    def _settings_page_card(self) -> QFrame:
        card, layout = pane("card", 22, 13)
        layout.addWidget(label("Appearance", "title"))
        layout.addWidget(label("Choose a theme or follow your Windows appearance.", "muted"))
        self.appearance_selector = QComboBox()
        for name, value in (("System", "system"), ("Light · Apple Arctic", "light"), ("Dark · Midnight Titanium", "dark")):
            self.appearance_selector.addItem(name, value)
        self.appearance_selector.setCurrentIndex(max(0, self.appearance_selector.findData(self.appearance)))
        self.appearance_selector.currentIndexChanged.connect(self._save_appearance)
        layout.addWidget(self.appearance_selector)
        layout.addSpacing(10)
        layout.addWidget(label("Connection", "title"))
        layout.addWidget(label("Update the server port when the connection is stopped.", "muted"))
        self.settings_button = button("Edit connection settings", symbol="settings")
        self.settings_button.clicked.connect(self.edit_settings)
        layout.addWidget(self.settings_button, alignment=Qt.AlignmentFlag.AlignLeft)
        return card

    def _load_appearance(self) -> str:
        from PySide6.QtCore import QSettings
        value = QSettings("PocketBridge", "PocketBridge").value("appearance", "system")
        return value if value in ("system", "light", "dark") else "system"

    def _save_appearance(self) -> None:
        from PySide6.QtCore import QSettings
        self.appearance = self.appearance_selector.currentData()
        QSettings("PocketBridge", "PocketBridge").setValue("appearance", self.appearance)
        self._apply_theme()

    def _apply_theme(self) -> None:
        mode = current_appearance(self.appearance)
        if mode == self._active_theme:
            return
        self._active_theme = mode
        self.setStyleSheet(stylesheet(mode))
        self.brand_icon.setPixmap(app_mark(36, mode))
        for nav in self.navigation.buttons():
            symbol = ("overview", "phone", "wifi", "settings")[self.navigation.id(nav)]
            nav.setIcon(icon(symbol, 19, palette(mode)["secondary"]))
        self.qr.set_theme(mode)

    def _pairing_card(self) -> QFrame:
        card, layout = pane("card", 22, 9)
        layout.addWidget(label("Pair a device", "title"))
        layout.addWidget(label("Scan with your phone’s camera, then enter the code.", "muted"))
        self.qr = QRCanvas()
        layout.addWidget(self.qr, alignment=Qt.AlignmentFlag.AlignHCenter)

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
            digit.setFixedSize(27, 37)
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
        self.url.setWordWrap(True)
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
        while self.devices_detail_list.count():
            item = self.devices_detail_list.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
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
            detailed, detail_layout = pane("inset", 11, 10, horizontal=True)
            detail_layout.addWidget(pictogram("phone", 36))
            info = QVBoxLayout()
            info.setSpacing(2)
            info.addWidget(label(device.name, "name"))
            info.addWidget(label(f"{'●  Connected' if device.online else '○  Offline'}  ·  {device.address}", "small"))
            detail_layout.addLayout(info, 1)
            action = button("Disconnect")
            action.setAccessibleName(f"Disconnect {device.name} at {device.address}")
            action.clicked.connect(lambda _checked=False, device_id=device.id: self.server.disconnect(device_id))
            detail_layout.addWidget(action)
            self.devices_detail_list.addWidget(detailed)
        count = sum(device.online for device in devices)
        self.device_count.setText(f"{count} online")
        pill_tone(self.device_count, "online" if count else "neutral")
        self.devices_detail_count.setText(f"{count} online")
        pill_tone(self.devices_detail_count, "online" if count else "neutral")
        self.devices_empty.setVisible(not devices)
        self.device_stack.setCurrentIndex(int(bool(devices)))

    def render(self) -> None:
        if self.appearance == "system":
            self._apply_theme()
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
        self.network_ip.setText(self.address or "Unavailable")
        self.url.setText(url or "Available when online")
        self.network_url.setText(url or "Available when online")
        self.network_status.setText(names[state])
        pill_tone(self.network_status, "online" if running else "neutral" if state == "stopped" else "pending")
        self.toggle.setText("Stop automatic reconnect" if self.want_server and state != "running" else {"stopped": "Start server", "starting": "Starting…", "running": "Stop server", "stopping": "Stopping…"}[state])
        self.toggle.setEnabled(self.want_server or (state == "stopped" and bool(self.address)))
        self.settings_button.setEnabled(state == "stopped")
        self.settings_button.setToolTip("Change the server port" if state == "stopped" else "Stop the server to change its port")
        self.copy_button.setEnabled(running)
        self.network_copy.setEnabled(running)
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
