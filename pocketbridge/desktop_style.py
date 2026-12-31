import qrcode
from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget


STYLE = """
QWidget { color: #f6f2ff; font-family: 'Segoe UI'; font-size: 14px; }
QScrollArea, QWidget#content, QWidget#deviceList { background: transparent; border: 0; }
QLabel#brand { font-size: 22px; font-weight: 700; }
QLabel#hero { font-size: 40px; font-weight: 700; color: #f9f6ff; }
QLabel#subtitle { font-size: 15px; color: #bcb3cf; }
QLabel#title { font-size: 19px; font-weight: 650; }
QLabel#muted { color: #b5abc6; }
QLabel#small { font-size: 12px; color: #afa5c0; }
QLabel#caption { font-size: 12px; color: #c8bcd9; font-weight: 650; }
QLabel#name { font-weight: 650; }
QLabel#error { color: #ffb6ca; font-size: 12px; }
QLabel#pill { border: 1px solid #554469; border-radius: 12px; padding: 3px 9px; color: #dbc9fb;
              background: rgba(162, 123, 220, 22); font-size: 12px; font-weight: 650; }
QLabel#pill[tone="online"] { color: #a3ebce; border-color: #3d655c; background: rgba(89, 188, 149, 23); }
QLabel#pill[tone="neutral"] { color: #c4bbd3; border-color: #50445d; background: rgba(164, 143, 191, 16); }
QLabel#pill[tone="pending"] { color: #f0d6a9; border-color: #665446; background: rgba(191, 151, 74, 18); }
QLabel#digit { border: 1px solid #5a4770; border-radius: 7px; background: #251d33; color: #efe4ff;
                font-family: 'Consolas'; font-size: 21px; font-weight: 700; }
QLabel#url { font-family: 'Consolas'; font-size: 13px; color: #dfcef7; }
QFrame#card { background: qlineargradient(x1:0, y1:0, x2:0.95, y2:1,
               stop:0 rgba(47, 38, 63, 226), stop:1 rgba(30, 25, 43, 229));
               border: 1px solid #483b57; border-radius: 22px; }
QFrame#inset { background: rgba(15, 12, 25, 100); border: 1px solid #493c59; border-radius: 12px; }
QFrame#empty { background: rgba(19, 14, 30, 82); border: 1px dashed #554564; border-radius: 13px; }
QFrame#rule { background: #3e344d; border: 0; }
QFrame#iconTile { background: rgba(164, 124, 233, 29); border: 1px solid #604a7a; border-radius: 12px; }
QPushButton { color: #e5d8fb; background: rgba(167, 130, 227, 20); border: 1px solid #5e4b73;
              padding: 7px 12px; border-radius: 9px; font-weight: 650; }
QPushButton:hover { background: rgba(176, 143, 236, 48); border-color: #9274b2; }
QPushButton:pressed { background: rgba(176, 143, 236, 66); }
QPushButton:focus { border-color: #d0b4ff; }
QPushButton:disabled { color: #91849f; border-color: #51425f; background: rgba(145, 120, 180, 12); }
QPushButton#primary { color: #25173a; border: 1px solid #d0b7ff;
              background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #d5bdff, stop:1 #ac8df2);
              border-radius: 11px; padding: 9px 14px; font-size: 14px; }
QPushButton#primary:hover { background: #dcc6ff; }
QPushButton#primary:pressed { background: #b69aef; }
QPushButton#primary:focus { border: 2px solid #f0e0ff; padding: 8px 13px; }
QPushButton#primary:disabled { color: #af9bc5; border: 1px solid #67547c; background: #413352; }
QPushButton#square { padding: 0; }
QDialog { background: #20192c; }
QSpinBox { background: #171220; border: 1px solid #6b5286; border-radius: 8px; padding: 6px 10px; }
QScrollBar:vertical { width: 8px; background: transparent; margin: 3px 0; }
QScrollBar::handle:vertical { background: #634d79; min-height: 28px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
"""


class Backdrop(QWidget):
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#15111f"))
        for x, y, radius, color in ((0.12, 0.0, 620, "#3e2b58"), (1.03, 0.29, 560, "#312348")):
            glow = QRadialGradient(self.width() * x, self.height() * y, radius)
            glow.setColorAt(0, QColor(color))
            glow.setColorAt(1, QColor(0, 0, 0, 0))
            painter.fillRect(self.rect(), glow)


def glyph(name: str, size: int = 24, color: str = "#d9c2ff", scale: float = 1) -> QPixmap:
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

    if name == "bridge":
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


def icon(name: str, size: int = 24, color: str = "#d9c2ff") -> QIcon:
    result = QIcon()
    for scale in (1, 2):
        result.addPixmap(glyph(name, size, color, scale))
    return result


def app_mark(size: int) -> QPixmap:
    result = QPixmap(size, size)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    paint = QRadialGradient(size * .2, size * .1, size)
    paint.setColorAt(0, QColor("#e5d4ff"))
    paint.setColorAt(1, QColor("#9d7ae9"))
    painter.setBrush(paint)
    painter.setPen(Qt.PenStyle.NoPen)
    inset = size * .02
    painter.drawRoundedRect(QRectF(inset, inset, size - inset * 2, size - inset * 2), size * .28, size * .28)
    mark_size = round(size * .65)
    painter.drawPixmap((size - mark_size) // 2, (size - mark_size) // 2, glyph("bridge", mark_size, "#24143e"))
    painter.end()
    return result


class QRCanvas(QWidget):
    def __init__(self):
        super().__init__()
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
        painter.setBrush(QColor("#f8f4ff" if self.matrix else "#251d32"))
        painter.setPen(QColor("#ffffff" if self.matrix else "#57446b"))
        painter.drawRoundedRect(canvas, 17, 17)

        if not self.matrix:
            painter.drawPixmap(66, 54, glyph("qr", 42, "#b39bd2"))
            painter.setPen(QColor("#cbb8e0"))
            font = QFont("Segoe UI")
            font.setPixelSize(12)
            painter.setFont(font)
            painter.drawText(QRectF(0, 103, 174, 21), Qt.AlignmentFlag.AlignCenter, "Server offline")
            return

        module = self.width() // len(self.matrix)
        inset = (self.width() - module * len(self.matrix)) // 2
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        ink = QColor("#160e22")
        for y, row in enumerate(self.matrix):
            for x, dark in enumerate(row):
                if dark:
                    painter.fillRect(inset + x * module, inset + y * module, module, module, ink)
