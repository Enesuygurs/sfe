"""Başlık çubuğu olmayan pencere: gölge, kenardan boyutlandırma, ekran kenarına yaslama ve küçültme canlandırması Windows'tan gelir.

Pencere Windows'a olağan (başlıklı) bir pencere olarak tanıtılır; yalnızca başlık alanı içeriğe bırakılır (WM_NCCALCSIZE).
"""
import ctypes
from ctypes import wintypes

from PySide6.QtCore import QEvent, QPointF, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QWidget

from core.winapi import IS_WINDOWS
from .theme import C

BAR = 40    # sürüklenebilen üst şerit
EDGE = 6    # boyutlandırma kenarı
WM_NCCALCSIZE, WM_NCHITTEST = 0x83, 0x84
GWL_STYLE = -16
WS_CAPTION, WS_THICKFRAME, WS_MINIMIZEBOX, WS_MAXIMIZEBOX, WS_SYSMENU = 0xC00000, 0x40000, 0x20000, 0x10000, 0x80000
SM_CXSIZEFRAME, SM_CYSIZEFRAME, SM_CXPADDEDBORDER = 32, 33, 92
HIT = {(-1, -1): 13, (0, -1): 12, (1, -1): 14, (-1, 0): 10, (1, 0): 11, (-1, 1): 16, (0, 1): 15, (1, 1): 17}


class _Margins(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int) for n in ('left', 'right', 'top', 'bottom')]


class _AppBar(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('hwnd', wintypes.HWND), ('message', wintypes.UINT), ('edge', wintypes.UINT),
                ('rect', wintypes.RECT), ('param', wintypes.LPARAM)]


if IS_WINDOWS:
    _user32 = ctypes.WinDLL('user32')
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.IsZoomed.argtypes = [wintypes.HWND]


def _taskbar_hides():
    bar = _AppBar(size=ctypes.sizeof(_AppBar))
    return bool(ctypes.windll.shell32.SHAppBarMessage(4, ctypes.byref(bar)) & 1)  # ABM_GETSTATE, ABS_AUTOHIDE


class CaptionButton(QAbstractButton):
    def __init__(self, kind, on_click):
        super().__init__()
        self.kind = kind
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName({'min': 'Minimize', 'max': 'Maximize', 'close': 'Close'}[kind])
        self.setFixedSize(QSize(46, 32))
        self.clicked.connect(lambda: on_click())

    def paintEvent(self, _event):
        p = QPainter(self)
        over = self.underMouse()
        if over:
            p.fillRect(self.rect(), QColor('#C42B1C' if self.kind == 'close' else C.raised))
        p.setPen(QPen(QColor('#FFFFFF' if over and self.kind == 'close' else C.text), 1))
        x, y = 18, 11
        if self.kind == 'min':
            p.drawLine(x, y + 5, x + 9, y + 5)
        elif self.kind == 'max':
            if self.window().isMaximized():
                p.drawRect(x, y + 2, 7, 7)
                p.drawLine(x + 2, y, x + 9, y)
                p.drawLine(x + 9, y, x + 9, y + 7)
            else:
                p.drawRect(x, y, 9, 9)
        else:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.drawLine(QPointF(x + .5, y + .5), QPointF(x + 9.5, y + 9.5))
            p.drawLine(QPointF(x + 9.5, y + .5), QPointF(x + .5, y + 9.5))

    def enterEvent(self, _event):
        self.update()

    def leaveEvent(self, _event):
        self.update()


class FramelessWindow(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint, objectName='window')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.buttons = QWidget(self)
        layout = QHBoxLayout(self.buttons)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        for kind, action in (('min', self.showMinimized), ('max', self.toggle_maximized), ('close', self.close)):
            layout.addWidget(CaptionButton(kind, action))
        self.buttons.adjustSize()
        if IS_WINDOWS and QGuiApplication.platformName() == 'windows':
            hwnd = int(self.winId())
            style = _user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
            _user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style | WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU)
            ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(wintypes.HWND(hwnd), ctypes.byref(_Margins(0, 0, 1, 0)))  # gölge
            _user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x37)  # çerçeveyi yeniden hesaplat

    def toggle_maximized(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.buttons.move(self.width() - self.buttons.width(), 0)
        self.buttons.raise_()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.buttons.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < BAR:
            self.windowHandle().startSystemMove()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < BAR:
            self.toggle_maximized()

    def nativeEvent(self, kind, message):
        if kind == b'windows_generic_MSG':
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_NCCALCSIZE and msg.wParam:
                if _user32.IsZoomed(msg.hWnd):  # büyütülen pencere ekranın dışına çerçeve kadar taşar
                    rect = wintypes.RECT.from_address(msg.lParam)
                    extra = _user32.GetSystemMetrics(SM_CXPADDEDBORDER)
                    dx, dy = _user32.GetSystemMetrics(SM_CXSIZEFRAME) + extra, _user32.GetSystemMetrics(SM_CYSIZEFRAME) + extra
                    rect.left, rect.top, rect.right, rect.bottom = rect.left + dx, rect.top + dy, rect.right - dx, rect.bottom - dy
                    if _taskbar_hides():
                        rect.bottom -= 2  # gizlenen görev çubuğu yine açılabilsin
                return True, 0
            if msg.message == WM_NCHITTEST and not _user32.IsZoomed(msg.hWnd):
                x, y = ctypes.c_short(msg.lParam & 0xFFFF).value, ctypes.c_short(msg.lParam >> 16 & 0xFFFF).value
                rect = wintypes.RECT()
                _user32.GetWindowRect(msg.hWnd, ctypes.byref(rect))
                edge = round(EDGE * self.devicePixelRatioF())
                side = ((x >= rect.right - edge) - (x < rect.left + edge), (y >= rect.bottom - edge) - (y < rect.top + edge))
                if side in HIT:
                    return True, HIT[side]
        return super().nativeEvent(kind, message)
