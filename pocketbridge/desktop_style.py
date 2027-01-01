import qrcode
from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget


THEMES = {
    "light": {
        "background": "#F5F5F7", "surface": "#FFFFFF", "accent": "#007AFF",
        "text": "#1D1D1F", "secondary": "#86868B", "border": "#E5E5EA",
        "sidebar": "#ECEEF2", "inset": "#F7F8FA", "selected": "#DDEBFF",
        "hover": "#E9F2FF", "disabled": "#B1B1B7", "on_accent": "#FFFFFF",
    },
    "dark": {
        "background": "#101114", "surface": "#1C1D21", "accent": "#7CA5FF",
        "text": "#F5F5F7", "secondary": "#98989D", "border": "#303238",
        "sidebar": "#18191D", "inset": "#24262C", "selected": "#293950",
        "hover": "#303748", "disabled": "#6C6D74", "on_accent": "#101114",
    },
}


def palette(mode: str) -> dict[str, str]:
    return THEMES["dark" if mode == "dark" else "light"]


def current_appearance(preference: str) -> str:
    if preference in ("light", "dark"):
        return preference
    from PySide6.QtWidgets import QApplication
    scheme = QApplication.styleHints().colorScheme()
    return "dark" if scheme == Qt.ColorScheme.Dark else "light"


def stylesheet(mode: str) -> str:
    c = palette(mode)
    return """
QWidget { color: %(text)s; font-family: 'Segoe UI'; font-size: 13px; }
QMainWindow, QWidget#content, QStackedWidget#pages { background: %(background)s; }
QScrollArea, QWidget#deviceList { background: transparent; border: 0; }
QFrame#sidebar { background: %(sidebar)s; border-right: 1px solid %(border)s; }
QLabel#brand { font-size: 18px; font-weight: 700; }
QLabel#hero { font-size: 32px; font-weight: 700; }
QLabel#subtitle { font-size: 14px; color: %(secondary)s; }
QLabel#title { font-size: 17px; font-weight: 650; }
QLabel#muted { color: %(secondary)s; }
QLabel#small { font-size: 12px; color: %(secondary)s; }
QLabel#eyebrow { color: %(secondary)s; font-size: 10px; font-weight: 700; }
QLabel#caption { font-size: 12px; color: %(secondary)s; font-weight: 650; }
QLabel#name { font-weight: 650; }
QLabel#error { color: #D45668; font-size: 12px; }
QLabel#pill { border: 1px solid %(border)s; border-radius: 12px; padding: 4px 9px;
              color: %(secondary)s; background: %(inset)s; font-size: 12px; font-weight: 650; }
QLabel#pill[tone="online"] { color: %(online)s; border-color: %(online_border)s; background: %(online_bg)s; }
QLabel#pill[tone="neutral"] { color: %(secondary)s; }
QLabel#pill[tone="pending"] { color: %(pending)s; }
QLabel#digit { border: 1px solid %(border)s; border-radius: 9px; background: %(inset)s;
                color: %(text)s; font-family: 'Consolas'; font-size: 19px; font-weight: 700; }
QLabel#url { font-family: 'Consolas'; font-size: 12px; color: %(text)s; }
QFrame#card { background: %(surface)s; border: 1px solid %(border)s; border-radius: 18px; }
QFrame#inset { background: %(inset)s; border: 1px solid %(border)s; border-radius: 11px; }
QFrame#empty { background: %(inset)s; border: 1px dashed %(border)s; border-radius: 12px; }
QFrame#iconTile { background: %(selected)s; border: 1px solid %(border)s; border-radius: 11px; }
QPushButton { color: %(text)s; background: %(surface)s; border: 1px solid %(border)s;
              padding: 8px 13px; border-radius: 10px; font-weight: 600; }
QPushButton:hover { background: %(hover)s; }
QPushButton:pressed { background: %(selected)s; }
QPushButton:focus { border-color: %(accent)s; }
QPushButton:disabled { color: %(disabled)s; border-color: %(border)s; background: %(inset)s; }
QPushButton#primary { color: %(on_accent)s; border: 1px solid %(accent)s;
              background: %(accent)s; border-radius: 11px; padding: 10px 14px; }
QPushButton#primary:hover { background: %(accent_hover)s; }
QPushButton#primary:disabled { color: %(disabled)s; border: 1px solid %(border)s; background: %(inset)s; }
QPushButton#square { padding: 0; }
QPushButton#nav { background: transparent; border: 0; border-radius: 10px;
                  padding: 12px 11px; text-align: left; font-size: 14px; }
QPushButton#nav:hover { background: %(hover)s; }
QPushButton#nav:checked { color: %(accent)s; background: %(selected)s; font-weight: 700; }
QDialog { background: %(background)s; }
QSpinBox, QComboBox { background: %(surface)s; color: %(text)s; border: 1px solid %(border)s;
                      border-radius: 9px; padding: 8px 10px; min-height: 23px; }
QComboBox QAbstractItemView { background: %(surface)s; color: %(text)s; selection-background-color: %(selected)s; }
QScrollBar:vertical { width: 8px; background: transparent; margin: 3px 0; }
QScrollBar::handle:vertical { background: %(border)s; min-height: 30px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
""" % dict(
        **c, online="#24865D" if mode == "light" else "#8DDEB2",
        online_border="#A9DFC2" if mode == "light" else "#315945",
        online_bg="#ECFAF2" if mode == "light" else "#21372C",
        pending="#AA791E" if mode == "light" else "#E8BD68",
        accent_hover="#0066D6" if mode == "light" else "#96B7FF",
    )


STYLE = stylesheet("light")


class Backdrop(QWidget):
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(palette(current_appearance(
            self.window().appearance if hasattr(self.window(), "appearance") else "system"
        ))["background"]))


def glyph(name: str, size: int = 24, color: str = "#007AFF", scale: float = 1) -> QPixmap:
    pixmap = QPixmap(round(size * scale), round(size * scale))
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 24, size / 24)
    pen = QPen(QColor(color), 1.55, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)

    def line(x1, y1, x2, y2):
        painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    def box(x, y, w, h, radius):
        painter.drawRoundedRect(QRectF(x, y, w, h), radius, radius)

    if name == "overview":
        for x, y in ((3.5, 3.5), (13, 3.5), (3.5, 13), (13, 13)):
            box(x, y, 7.5, 7.5, 1.5)
    elif name == "bridge":
        painter.translate(12, 12)
        painter.rotate(-38)
        box(-8, -4.4, 10.4, 6.4, 3)
        box(-2.4, -2, 10.4, 6.4, 3)
    elif name == "phone":
        box(6.8, 2.7, 10.4, 18.6, 2.4)
        line(10.4, 5.5, 13.6, 5.5)
        line(11.4, 18.5, 12.6, 18.5)
    elif name == "server":
        box(3.5, 4, 17, 7, 2)
        box(3.5, 13, 17, 7, 2)
        painter.drawPoint(QPointF(7.4, 7.5))
        painter.drawPoint(QPointF(7.4, 16.5))
        line(12, 7.5, 16.7, 7.5)
        line(12, 16.5, 16.7, 16.5)
    elif name == "settings":
        for y, x in ((6, 9), (12, 15), (18, 10)):
            line(3, y, x - 2, y)
            line(x + 2, y, 21, y)
            painter.drawEllipse(QPointF(x, y), 2, 2)
    elif name == "refresh":
        painter.drawArc(QRectF(4.5, 4.5, 15, 15), 50 * 16, 290 * 16)
        line(16.7, 4.5, 20, 4.5)
        line(20, 4.5, 20, 8)
        line(20, 8, 16.4, 8)
    elif name == "copy":
        box(8, 8, 11, 12, 2)
        line(5.1, 15.8, 5.1, 5.2)
        line(5.1, 5.2, 15.5, 5.2)
    elif name == "wifi":
        painter.drawArc(QRectF(1.5, 5.5, 21, 20), 51 * 16, 78 * 16)
        painter.drawArc(QRectF(5.9, 10, 12.2, 12), 48 * 16, 84 * 16)
        painter.drawEllipse(QPointF(12, 17), 0.65, 0.65)
    elif name == "qr":
        for x, y in ((3, 3), (14, 3), (3, 14)):
            box(x, y, 7, 7, 1)
            painter.drawPoint(QPointF(x + 3.5, y + 3.5))
        line(14, 14, 17, 14)
        line(17, 14, 17, 18)
        line(17, 18, 21, 18)
        painter.drawPoint(QPointF(14.5, 20.5))
        painter.drawPoint(QPointF(20.5, 14.5))
    painter.end()
    return pixmap


def icon(name: str, size: int = 24, color: str = "#007AFF") -> QIcon:
    result = QIcon()
    for scale in (1, 2):
        result.addPixmap(glyph(name, size, color, scale))
    return result


def app_mark(size: int, mode: str = "light") -> QPixmap:
    result = QPixmap(size, size)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(palette(mode)["accent"]))
    painter.setPen(Qt.PenStyle.NoPen)
    inset = size * .02
    painter.drawRoundedRect(QRectF(inset, inset, size - inset * 2, size - inset * 2), size * .28, size * .28)
    mark_size = round(size * .65)
    painter.drawPixmap((size - mark_size) // 2, (size - mark_size) // 2,
                       glyph("bridge", mark_size, palette(mode)["on_accent"]))
    painter.end()
    return result


class QRCanvas(QWidget):
    def __init__(self):
        super().__init__()
        self.mode = "light"
        self.setFixedSize(QSize(174, 174))
        self.matrix: list[list[bool]] = []
        self.opacity = QGraphicsOpacityEffect(self, opacity=1.0)
        self.setGraphicsEffect(self.opacity)
        self.reveal = QPropertyAnimation(self.opacity, b"opacity", self)
        self.reveal.setDuration(190)
        self.reveal.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.reveal.setStartValue(0.55)
        self.reveal.setEndValue(1.0)
        self.setAccessibleName("QR code unavailable while the server is offline")

    def set_theme(self, mode: str) -> None:
        self.mode = mode
        self.update()

    def set_url(self, url: str) -> None:
        self.setAccessibleName(f"Scan to open {url}" if url else "QR code unavailable while the server is offline")
        self.matrix = []
        self.reveal.stop()
        self.opacity.setOpacity(1.0)
        if url:
            qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
            qr.add_data(url)
            self.matrix = qr.get_matrix()
            self.reveal.start()
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        canvas = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        c = palette(self.mode)
        painter.setBrush(QColor("#FFFFFF" if self.matrix else c["inset"]))
        painter.setPen(QColor(c["border"]))
        painter.drawRoundedRect(canvas, 17, 17)

        if not self.matrix:
            painter.drawPixmap(66, 54, glyph("qr", 42, c["secondary"]))
            painter.setPen(QColor(c["secondary"]))
            font = QFont("Segoe UI")
            font.setPixelSize(12)
            painter.setFont(font)
            painter.drawText(QRectF(0, 103, 174, 21), Qt.AlignmentFlag.AlignCenter, "Server offline")
            return

        module = self.width() // len(self.matrix)
        inset = (self.width() - module * len(self.matrix)) // 2
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        ink = QColor("#101114")
        for y, row in enumerate(self.matrix):
            for x, dark in enumerate(row):
                if dark:
                    painter.fillRect(inset + x * module, inset + y * module, module, module, ink)
