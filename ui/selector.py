"""Tarama bölgesini fareyle seçme. Her ekran için ayrı bir pencere açılır, seçilen yer karartılmadan görünür."""
from PySide6.QtCore import QObject, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QRegion
from PySide6.QtWidgets import QWidget

from config_manager import SETTINGS, get_lang
from core.imaging import region_valid
from .overlay import brackets
from .theme import font

MIN_SIZE = 10


def normalize(x1, y1, x2, y2):
    """İki köşeden {left, top, width, height}; çok küçükse None."""
    left, top, width, height = min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)
    if width <= MIN_SIZE or height <= MIN_SIZE:
        return None
    return {'left': left, 'top': top, 'width': width, 'height': height}


def pill(p, text, center, px=15):
    p.setFont(font(px, 600))
    width = p.fontMetrics().horizontalAdvance(text) + 32
    height = px + 21
    area = QRectF(center.x() - width / 2, center.y() - height / 2, width, height)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(17, 19, 21, 235))
    p.drawRoundedRect(area, height / 2, height / 2)
    p.setPen(QColor('#F2F4F5'))
    p.drawText(area, Qt.AlignmentFlag.AlignCenter, text)


class _Pane(QWidget):
    def __init__(self, screen, owner):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setGeometry(screen.geometry())
        self.owner, self.ratio, self.origin = owner, screen.devicePixelRatio(), screen.geometry().topLeft()
        self.start = self.at = None

    def physical(self, point):
        return round(self.origin.x() + point.x() * self.ratio), round(self.origin.y() + point.y() * self.ratio)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = self.at = event.position()
            self.update()
        else:
            self.owner.finish(None)

    def mouseMoveEvent(self, event):
        inside = event.position()
        self.at = QPointF(max(0, min(inside.x(), self.width())), max(0, min(inside.y(), self.height())))
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.start is not None:
            self.owner.finish(normalize(*self.physical(self.start), *self.physical(self.at)))

    def leaveEvent(self, _event):
        if self.start is None:
            self.at = None
            self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.owner.finish(None)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        chosen = QRectF(self.start, self.at).normalized() if self.start is not None else QRectF()
        if chosen.width() > 1 and chosen.height() > 1:
            p.setClipRegion(QRegion(self.rect()) - QRegion(chosen.toRect()))
        p.fillRect(self.rect(), QColor(9, 11, 12, 150))
        p.setClipping(False)
        if chosen.width() > 1 and chosen.height() > 1:
            p.fillRect(chosen, QColor(0, 0, 0, 1))  # bütünüyle saydam yer fareyi alttaki pencereye kaptırır
            p.setPen(QPen(QColor(189, 235, 61, 150), 1))
            p.drawRect(chosen)
            brackets(p, chosen, '#BDEB3D')
            size = f'{round(chosen.width() * self.ratio)} × {round(chosen.height() * self.ratio)}'
            below = chosen.bottom() + 26 if chosen.bottom() + 44 < self.height() else chosen.top() - 26
            pill(p, size, QPointF(chosen.center().x(), below), 13)
            return
        s = SETTINGS
        if region_valid(s):  # şimdiki alan
            left = (s['left'] - self.origin.x()) / self.ratio
            top = (s['top'] - self.origin.y()) / self.ratio
            brackets(p, QRectF(left, top, s['width'] / self.ratio, s['height'] / self.ratio), QColor(255, 255, 255, 140), width=2)
        if self.at is not None:
            p.setPen(QPen(QColor(255, 255, 255, 70), 1))
            p.drawLine(QPointF(0, self.at.y()), QPointF(self.width(), self.at.y()))
            p.drawLine(QPointF(self.at.x(), 0), QPointF(self.at.x(), self.height()))
        pill(p, self.owner.hint, QPointF(self.width() / 2, 72))


class AreaSelector(QObject):
    def __init__(self, on_done, hint='selector_hint'):
        super().__init__()
        self.hint = get_lang(hint)
        self.on_done = on_done
        self.panes = [_Pane(screen, self) for screen in QGuiApplication.screens()]
        for pane in self.panes:
            pane.show()
        self.panes[0].activateWindow()
        self.panes[0].raise_()
        self.panes[0].setFocus()

    def finish(self, region):
        panes, self.panes = self.panes, []
        for pane in panes:
            pane.hide()
            pane.deleteLater()
        if panes:
            self.on_done(region)
