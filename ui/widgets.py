"""Arayüzün ortak bileşenleri. Hepsi klavyeyle kullanılabilir; tekerlek, sayfa kaydırılırken değer değiştirmez."""
from PySide6.QtCore import (QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, Property,
                            Signal)
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QButtonGroup, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QListView, QPlainTextEdit, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget)

from config_manager import get_lang
from .icons import icon, pixmap
from .theme import C, font


def label(text='', tone='', px=14, weight=400, wrap=False, display=False):
    result = QLabel(text)
    result.setFont(font(px, weight, display))
    result.setTextFormat(Qt.TextFormat.PlainText)
    if tone:
        result.setProperty('tone', tone)
    if wrap:
        result.setWordWrap(True)
        result.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
    return result


def button(text, on_click=None, kind='', name=None):
    result = QPushButton(text)
    result.setCursor(Qt.CursorShape.PointingHandCursor)
    if kind:
        result.setProperty('kind', kind)
    if name:
        color = {'primary': C.accent_ink, 'danger': C.danger, 'ghost': C.muted}.get(kind, C.text)
        result.setIcon(icon(name, color, gap=5 if text else 0))
        result.setIconSize(QSize(23 if text else 18, 18))
        if not text:
            result.setProperty('square', True)
    if on_click:
        result.clicked.connect(lambda _=False: on_click())
    return result


def row_layout(*widgets, spacing=8, margins=(0, 0, 0, 0), vertical=False):
    layout = QVBoxLayout() if vertical else QHBoxLayout()
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    for w in widgets:
        if w is None:
            layout.addStretch(1)
        elif isinstance(w, QWidget):
            layout.addWidget(w)
        else:
            layout.addLayout(w)
    return layout


def box(*widgets, **options):
    result = QWidget()
    result.setLayout(row_layout(*widgets, **options))
    return result


class Card(QFrame):
    """Satırları bir arada tutan yüzey."""

    def __init__(self):
        super().__init__(objectName='card')
        self.column = row_layout(vertical=True, spacing=0, margins=(0, 4, 0, 4))
        self.setLayout(self.column)

    def add(self, widget):
        self.column.addWidget(widget)
        return widget


class Row(QWidget):
    """Solda başlık ve açıklama, sağda denetim. `below` ise denetim alta, tam genişliğe geçer."""

    def __init__(self, title, control=None, hint='', below=False):
        super().__init__()
        self.title = label(title, wrap=True)
        self.hint = label(hint, 'muted', 12, wrap=True)
        if not hint:  # üst öğesi olmayan bir etiketi göstermek ayrı bir pencere açar
            self.hint.hide()
        texts = row_layout(self.title, self.hint, vertical=True, spacing=2)
        if below:
            layout = row_layout(texts, vertical=True, spacing=10, margins=(18, 13, 18, 15))
        else:
            layout = row_layout(margins=(18, 10, 14, 10), spacing=20)
            layout.addLayout(texts, 1)
        if control:
            layout.addWidget(control, 0, Qt.AlignmentFlag(0) if below else Qt.AlignmentFlag.AlignVCenter)
        self.setLayout(layout)
        self.setMinimumHeight(54)

    def set_shown(self, shown):
        self.setVisible(shown)


class Switch(QAbstractButton):
    def __init__(self, checked=False):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self._at = float(checked)
        self._move = QPropertyAnimation(self, b'at', self, duration=130, easingCurve=QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(42, 24)

    def _animate(self, on):
        self._move.stop()
        self._move.setEndValue(float(on))
        self._move.start()

    def _get(self):
        return self._at

    def _set(self, value):
        self._at = value
        self.update()
    at = Property(float, _get, _set)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(2, 2, 38, 20)
        p.setPen(Qt.PenStyle.NoPen)
        on, off = (C.accent_hover, C.faint) if self.hasFocus() else (C.accent, C.line2)
        p.setBrush(QColor(on if self.isChecked() else off))
        p.drawRoundedRect(track, 10, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C.accent_ink if self.isChecked() else '#FFFFFF'))
        p.drawEllipse(QPointF(12 + 18 * self._at, 12), 7, 7)


class Segments(QFrame):
    """Az sayıda seçenek için yan yana düğmeler."""
    changed = Signal(object)

    def __init__(self, options, value):
        super().__init__(objectName='segments')
        self.setLayout(row_layout(spacing=2, margins=(3, 3, 3, 3)))
        self.group = QButtonGroup(self)
        self.values = []
        for i, (text, option) in enumerate(options.items()):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.values.append(option)
            self.group.addButton(b, i)
            self.layout().addWidget(b)
        self.set(value)
        self.group.idClicked.connect(lambda i: self.changed.emit(self.values[i]))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set(self, value):
        if value in self.values:
            self.group.button(self.values.index(value)).setChecked(True)


class Select(QComboBox):
    changed = Signal(object)

    def __init__(self, options=None, value=None, width=220):
        super().__init__()
        view = QListView(objectName='popup')
        view.setUniformItemSizes(True)
        view.setFont(font(14))
        self.setView(view)
        popup = view.window()
        popup.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMaxVisibleItems(12)
        self.setFixedWidth(width)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.set_options(options or {}, value)
        self.activated.connect(lambda _i: self.changed.emit(self.currentData()))

    def set_options(self, options, value):
        self.clear()
        for text, option in options.items():
            self.addItem(text, option)
        self.set(value)

    def set(self, value):
        self.setCurrentIndex(self.findData(value))

    def wheelEvent(self, event):
        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        QPainter(self).drawPixmap(self.width() - 27, (self.height() - 18) // 2, pixmap('down', C.muted))


class _Spin(QDoubleSpinBox):
    def wheelEvent(self, event):
        event.ignore()

    def textFromValue(self, value):
        return f'{value:.{self.decimals()}f}'.rstrip('0').rstrip('.') if self.decimals() else str(int(value))


class Stepper(QFrame):
    """Sayı alanı: − değer +. Sıfırın özel anlamı varsa (kapalı) sayı yerine o yazılır."""
    changed = Signal(object)

    def __init__(self, value, low, high, step=1, unit='', zero=''):
        super().__init__(objectName='stepper')
        self.spin = _Spin()
        self.spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.spin.setDecimals(2 if isinstance(step, float) else 0)
        self.spin.setRange(low, high)
        self.spin.setSingleStep(step)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin.setKeyboardTracking(False)
        if unit:
            self.spin.setSuffix(' ' + unit)
        if zero:
            self.spin.setSpecialValueText(zero)
        self.spin.setFixedWidth(82)
        self._whole = not isinstance(step, float)
        self.set(value)
        minus, plus = button('', self.spin.stepDown, 'ghost', 'minus'), button('', self.spin.stepUp, 'ghost', 'plus')
        for b in (minus, plus):
            b.setAutoRepeat(True)
        self.setLayout(row_layout(minus, self.spin, plus, spacing=0))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.spin.valueChanged.connect(lambda v: self.changed.emit(int(v) if self._whole else round(v, 3)))

    def set(self, value):
        self.spin.blockSignals(True)
        self.spin.setValue(value)
        self.spin.blockSignals(False)


class Track(QSlider):
    """Dolu kısmı vurgu renginde, elle çizilen kaydırıcı."""

    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        self.setFixedHeight(24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event):
        event.ignore()

    def _value_at(self, x):
        share = min(1.0, max(0.0, (x - 9) / max(1, self.width() - 18)))
        return round(self.minimum() + share * (self.maximum() - self.minimum()))

    def mousePressEvent(self, event):
        self.setSliderDown(True)
        self.setValue(self._value_at(event.position().x()))

    def mouseMoveEvent(self, event):
        self.setValue(self._value_at(event.position().x()))

    def mouseReleaseEvent(self, _event):
        self.setSliderDown(False)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        share = (self.value() - self.minimum()) / max(1, self.maximum() - self.minimum())
        x, y = 9 + share * (self.width() - 18), self.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C.line2))
        p.drawRoundedRect(QRectF(7, y - 2, self.width() - 14, 4), 2, 2)
        p.setBrush(QColor(C.accent))
        p.drawRoundedRect(QRectF(7, y - 2, x - 7, 4), 2, 2)
        _knob(p, x, y, self.hasFocus())


def _knob(p, x, y, focused):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(C.accent_text if focused else C.text))
    p.drawEllipse(QPointF(x, y), 7.5, 7.5)


class Slider(QWidget):
    """Kaydırıcı ve yanında değeri. scale: gösterilen tamsayının ayardaki karşılığı (0.05 -> %5)."""
    changed = Signal(object)

    def __init__(self, value, low, high, scale=1, unit='', step=1):
        super().__init__()
        self.scale, self.unit, self.step = scale, unit, step
        self.track = Track()
        self.track.setRange(round(low / scale / step), round(high / scale / step))
        self.track.setFixedWidth(180)
        self.value = label('', 'muted', 13)
        self.value.setFixedWidth(52)
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setLayout(row_layout(self.track, self.value, spacing=8))
        self.set(value)
        self.track.valueChanged.connect(self._moved)

    def _show(self):
        number = self.track.value() * self.step
        self.value.setText(f'%{number}' if self.unit == '%' and get_lang('percent_first') == '1' else f'{number}{self.unit}')

    def _moved(self, position):
        self._show()
        value = position * self.step * self.scale
        self.changed.emit(round(value, 3) if isinstance(self.scale, float) else value)

    def set(self, value):
        self.track.blockSignals(True)
        self.track.setValue(round(value / self.scale / self.step))
        self.track.blockSignals(False)
        self.track.update()
        self._show()


class RangeSlider(QWidget):
    """İki uçlu aralık; zemininde rengin kendisi görünür. Renk tonunda alt uç üst ucu geçebilir (kırmızı iki uçtadır)."""
    changed = Signal(int, int)

    def __init__(self, low, high, maximum, colors, wraps=False):
        super().__init__()
        self.low, self.high, self.maximum, self.colors, self.wraps = low, high, maximum, colors, wraps
        self._active = None
        self._last = 0
        self.setFixedHeight(30)
        self.setMinimumWidth(180)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set(self, low, high):
        self.low, self.high = low, high
        self.update()

    def set_colors(self, colors):
        self.colors = colors
        self.update()

    def _x(self, value):
        return 9 + value / self.maximum * (self.width() - 18)

    def _move(self, which, value):
        value = min(self.maximum, max(0, value))
        if which == 0:
            self.low = value if self.wraps else min(value, self.high)
        else:
            self.high = value if self.wraps else max(value, self.low)
        self.update()
        self.changed.emit(self.low, self.high)

    def mousePressEvent(self, event):
        x = event.position().x()
        near = [abs(x - self._x(self.low)), abs(x - self._x(self.high))]
        self._active = self._last = 0 if near[0] < near[1] or (near[0] == near[1] and x < self._x(self.low)) else 1
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        if self._active is not None:
            self._move(self._active, round((event.position().x() - 9) / max(1, self.width() - 18) * self.maximum))

    def mouseReleaseEvent(self, _event):
        self._active = None

    def keyPressEvent(self, event):
        """Sol/sağ: son kullanılan ucu oynatır, yukarı/aşağı: diğer uca geçer."""
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = 1 if event.key() == Qt.Key.Key_Right else -1
            self._move(self._last, (self.low, self.high)[self._last] + step)
        elif event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self._last = 1 - self._last
            self.update()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bar = QRectF(9, self.height() / 2 - 5, self.width() - 18, 10)
        gradient = QLinearGradient(bar.topLeft(), bar.topRight())
        for i, color in enumerate(self.colors):
            gradient.setColorAt(i / (len(self.colors) - 1), QColor(color))
        clip = QPainterPath()
        clip.addRoundedRect(bar, 5, 5)
        p.save()
        p.setClipPath(clip)
        p.fillRect(bar, gradient)
        shade = QColor(C.surface)
        shade.setAlphaF(0.82)
        a, b = self._x(self.low), self._x(self.high)
        outside = [(bar.left(), a), (b, bar.right())] if self.low <= self.high else [(b, a)]
        for left, right in outside:
            p.fillRect(QRectF(left, bar.top(), right - left, bar.height()), shade)
        p.restore()
        for i, x in enumerate((a, b)):
            _knob(p, x, self.height() / 2, self.hasFocus() and i == self._last)


class KeyField(QAbstractButton):
    """Kısayol alanı: tuşları kapak olarak çizer, tıklanınca yeni tuşu bekler."""
    listening = Signal(bool)
    changed = Signal(str)

    def __init__(self, value):
        super().__init__()
        self.keys = value
        self.waiting = False
        self._pending = False
        self.setFixedSize(220, 36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.clicked.connect(self.start)

    def set(self, value):
        self.keys = value
        self.update()

    def start(self):
        if not self.waiting:
            self.waiting = True
            self.listening.emit(True)
            self.setFocus()
            self.update()

    def _stop(self, value=None):
        if self.waiting:
            self.waiting = False
            if value is not None and value != self.keys:
                self.keys = value
                self.changed.emit(value)
            self.update()
            self._pending = True  # tuş hâlâ basılı; bırakılınca kısayollar yeniden açılır

    def _release(self):
        if self._pending:
            self._pending = False
            self.listening.emit(False)

    def event(self, event):
        if self.waiting and event.type() == QEvent.Type.ShortcutOverride:
            event.accept()
            return True
        if self.waiting and event.type() == QEvent.Type.KeyPress:
            self._captured(event)
            return True
        return super().event(event)

    def _captured(self, event):
        from core.hotkeys import from_key_event
        if event.key() == Qt.Key.Key_Escape:
            self._stop()
        elif event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self._stop('')
        else:
            m, mod = event.modifiers(), Qt.KeyboardModifier
            keys = from_key_event(event.nativeVirtualKey(), event.text(), bool(m & mod.ControlModifier),
                                  bool(m & mod.AltModifier), bool(m & mod.ShiftModifier))
            if keys:
                self._stop(keys)

    def keyReleaseEvent(self, event):
        if self._pending and not event.isAutoRepeat():
            self._release()
        else:
            super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        self._stop()
        self._release()
        super().focusOutEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C.accent_soft if self.waiting or self.hasFocus() else C.hover if self.underMouse() else C.raised))
        p.drawRoundedRect(area, 8, 8)
        if self.waiting or not self.keys:
            p.setFont(font(13))
            p.setPen(QColor(C.accent_text if self.waiting else C.faint))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, get_lang('hotkey_press' if self.waiting else 'hotkey_none'))
            return
        draw_keys(p, self.keys, QRectF(self.rect()))

    def enterEvent(self, _event):
        self.update()

    def leaveEvent(self, _event):
        self.update()


def draw_keys(p, keys, area, align=0.5):
    """'ctrl+f8' -> yan yana iki tuş kapağı."""
    names = [k.upper() if len(k) < 3 else k.capitalize() for k in keys.split('+')]
    p.setFont(font(12, 600))
    widths = [max(24, p.fontMetrics().horizontalAdvance(n) + 16) for n in names]
    x = area.left() + (area.width() - sum(widths) - 5 * (len(names) - 1)) * align
    for name, w in zip(names, widths):
        cap = QRectF(x, area.center().y() - 11, w, 22)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C.line2))
        p.drawRoundedRect(cap, 5, 5)
        p.setPen(QColor(C.text))
        p.drawText(cap, Qt.AlignmentFlag.AlignCenter, name)
        x += w + 5


class KeyCaps(QWidget):
    """Yalnızca gösterim: tuş kapakları."""

    def __init__(self, keys=''):
        super().__init__()
        self.set(keys)

    def set(self, keys):
        self.keys = keys
        self.setFixedSize(sum(max(24, 9 * len(k) + 16) + 5 for k in keys.split('+')) if keys else 0, 26)
        self.update()

    def paintEvent(self, _event):
        if self.keys:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            draw_keys(p, self.keys, QRectF(self.rect()))


# --- Renk seçimi ---

class _Plane(QWidget):
    """Doygunluk (yatay) ve parlaklık (dikey) alanı."""
    picked = Signal(float, float)

    def __init__(self):
        super().__init__()
        self.hue, self.s, self.v = 0.0, 0.0, 1.0
        self.setFixedSize(236, 140)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()), 8, 8)
        p.setClipPath(clip)
        across = QLinearGradient(0, 0, self.width(), 0)
        across.setColorAt(0, QColor('#FFFFFF'))
        across.setColorAt(1, QColor.fromHsvF(self.hue, 1, 1))
        p.fillRect(self.rect(), across)
        down = QLinearGradient(0, 0, 0, self.height())
        down.setColorAt(0, QColor(0, 0, 0, 0))
        down.setColorAt(1, QColor(0, 0, 0))
        p.fillRect(self.rect(), down)
        p.setClipping(False)
        p.setBrush(QColor.fromHsvF(self.hue, self.s, self.v))
        p.setPen(QPen(QColor('#FFFFFF'), 2))
        p.drawEllipse(QPointF(7 + self.s * (self.width() - 14), 7 + (1 - self.v) * (self.height() - 14)), 6, 6)

    def mousePressEvent(self, event):
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        clamp = lambda v: min(1.0, max(0.0, v))
        self.s = clamp((event.position().x() - 7) / (self.width() - 14))
        self.v = 1 - clamp((event.position().y() - 7) / (self.height() - 14))
        self.update()
        self.picked.emit(self.s, self.v)


class _Hue(QWidget):
    picked = Signal(float)

    def __init__(self):
        super().__init__()
        self.hue = 0.0
        self.setFixedSize(236, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        gradient = QLinearGradient(8, 0, self.width() - 8, 0)
        for i in range(13):
            gradient.setColorAt(i / 12, QColor.fromHsvF(min(i / 12, 0.999), 1, 1))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gradient)
        p.drawRoundedRect(QRectF(0, 6, self.width(), 10), 5, 5)
        _knob(p, 8 + self.hue * (self.width() - 16), 11, False)

    def mousePressEvent(self, event):
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        self.hue = min(0.999, max(0.0, (event.position().x() - 8) / (self.width() - 16)))
        self.update()
        self.picked.emit(self.hue)


PRESETS = ('#FFFFFF', '#FFE98A', '#FFD21F', '#BDEB3D', '#7FE7E0', '#8FC7FF', '#FF9C8A', '#9AA2AA', '#1E2125', '#000000')


class ColorPopover(QFrame):
    changed = Signal(str)

    def __init__(self, color, parent):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        body = QFrame(objectName='popover')
        body.setFixedWidth(236 + 28)
        self.setLayout(row_layout(body))
        self.plane, self.hue = _Plane(), _Hue()
        self.hex = QLineEdit()
        self.hex.setMaxLength(24)
        swatches = row_layout(spacing=5)
        for value in PRESETS:
            swatch = Swatch(value, 19)
            swatch.clicked.connect(lambda _=False, v=value: self._choose(QColor(v)))
            swatches.addWidget(swatch)
        body.setLayout(row_layout(self.plane, self.hue, swatches, self.hex, vertical=True, spacing=10, margins=(14, 14, 14, 14)))
        self.plane.picked.connect(lambda s, v: self._choose(QColor.fromHsvF(self.plane.hue, s, v), keep=True))
        self.hue.picked.connect(self._hue)
        self.hex.textEdited.connect(self._typed)
        self.hex.returnPressed.connect(self.close)
        self._show(QColor(color))

    def _show(self, color, keep=False):
        if not keep:
            h, s, v, _ = color.getHsvF()
            self.plane.hue = self.hue.hue = min(max(h, 0.0), 0.999) if h >= 0 else self.hue.hue
            self.plane.s, self.plane.v = s, v
            self.plane.update()
            self.hue.update()
        self.hex.setText(color.name().upper())

    def _choose(self, color, keep=False):
        self._show(color, keep)
        self.changed.emit(color.name())

    def _hue(self, hue):
        self.plane.hue = hue
        self.plane.update()
        self._choose(QColor.fromHsvF(hue, self.plane.s, self.plane.v), keep=True)

    def _typed(self, text):
        color = QColor(text if text.startswith('#') or not text[:1].isdigit() else '#' + text)
        if color.isValid() and (len(text.lstrip('#')) == 6 or not text.startswith('#')):
            position = self.hex.cursorPosition()
            h, s, v, _ = color.getHsvF()
            self.plane.hue = self.hue.hue = max(h, 0.0) if h >= 0 else self.hue.hue
            self.plane.s, self.plane.v = s, v
            self.plane.update()
            self.hue.update()
            self.hex.setCursorPosition(position)
            self.changed.emit(color.name())


class Swatch(QAbstractButton):
    def __init__(self, color, size=24):
        super().__init__()
        self.color = color
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(self.color))
        p.setPen(Qt.PenStyle.NoPen)
        gap = 3 if self.underMouse() or self.hasFocus() else 1
        p.drawRoundedRect(QRectF(self.rect()).adjusted(gap, gap, -gap, -gap), 5, 5)


class ColorField(QPushButton):
    changed = Signal(str)

    def __init__(self, value):
        super().__init__()
        self.setFixedWidth(130)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet('QPushButton { text-align: left; padding-left: 38px; }')
        self.set(value)
        self.clicked.connect(self._open)

    def set(self, value):
        self.color = value if QColor(value).isValid() else '#ffffff'
        self.setText(QColor(self.color).name().upper())
        self.update()

    def _open(self):
        popover = self.popover = ColorPopover(self.color, self)
        popover.changed.connect(lambda c: (self.set(c), self.changed.emit(c)))
        popover.adjustSize()
        place_popup(popover, self)
        popover.show()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(self.color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(9, self.height() / 2 - 9, 18, 18), 5, 5)


def place_popup(popup, anchor):
    """Açılır pencereyi alanın altına, sığmazsa üstüne koyar."""
    size, screen = popup.sizeHint(), anchor.screen().availableGeometry()
    corner = anchor.mapToGlobal(QPoint(anchor.width() - size.width(), anchor.height() + 4))
    if corner.y() + size.height() > screen.bottom():
        corner.setY(anchor.mapToGlobal(QPoint(0, 0)).y() - size.height() - 4)
    corner.setX(max(screen.left() + 4, corner.x()))
    popup.setGeometry(QRect(corner, size))


# --- Bildirim ve onay ---

class Banner(QFrame):
    """Kullanıcının bir şey yapmasını gerektiren durum."""

    def __init__(self, text, action, on_click):
        super().__init__(objectName='banner')
        mark = QLabel()
        mark.setPixmap(pixmap('alert', C.warn, 20))
        self.text = label(text, wrap=True)
        self.setLayout(row_layout(mark, spacing=12, margins=(16, 10, 12, 10)))
        self.layout().addWidget(self.text, 1)
        self.layout().addWidget(button(action, on_click))


class Toast(QFrame):
    def __init__(self, parent):
        super().__init__(parent, objectName='toast')
        self.text = label('', px=13, weight=600)
        self.setLayout(row_layout(self.text, margins=(16, 10, 16, 10)))
        self._timer = QTimer(self, singleShot=True, interval=2600)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_text(self, text):
        self.text.setText(text)
        self.adjustSize()
        self.place()
        self.show()
        self.raise_()
        self._timer.start()

    def place(self):
        self.move((self.parentWidget().width() - self.width()) // 2, self.parentWidget().height() - self.height() - 24)


class Confirm(QWidget):
    """Pencerenin içinde açılan onay kutusu. Esc vazgeçer."""

    def __init__(self, parent, title, body, action, on_accept, danger=True, content=''):
        """content: kutuda gösterilecek uzun metin (salt okunur)."""
        super().__init__(parent)
        self.on_accept = on_accept
        card = QFrame(objectName='popover')
        card.setFixedWidth(560 if content else 400)
        self.cancel = button(get_lang('settings_button_cancel'), self.close)
        self.accept = button(action, self._accept, 'danger' if danger else 'primary')
        actions = row_layout(None, self.cancel, self.accept)
        parts = [label(title, px=17, weight=600, wrap=True)] + ([label(body, 'muted', wrap=True)] if body else [])
        layout = row_layout(*parts, vertical=True, spacing=8, margins=(24, 22, 24, 20))
        if content:
            view = QPlainTextEdit(content, readOnly=True)
            view.setFixedHeight(240)
            layout.addSpacing(6)
            layout.addWidget(view)
        layout.addSpacing(12)
        layout.addLayout(actions)
        card.setLayout(layout)
        self.setLayout(row_layout(None, row_layout(None, card, None), None, vertical=True))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setGeometry(parent.rect())
        parent.installEventFilter(self)
        self.setTabOrder(self.cancel, self.accept)
        self.show()
        self.raise_()
        self.cancel.setFocus()

    def _accept(self):
        self.close()
        self.on_accept()

    def eventFilter(self, _watched, event):
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(self.parentWidget().rect())
        return False

    def focusNextPrevChild(self, _next):
        (self.accept if self.cancel.hasFocus() else self.cancel).setFocus()
        return True

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()

    def paintEvent(self, _event):
        QPainter(self).fillRect(self.rect(), QColor(0, 0, 0, 130))
