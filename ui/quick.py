"""Bir kerelik alan çevirisi: seçilen yerin altında beliren kart. Dışına tıklayınca ya da Esc ile kapanır."""
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFrame, QScrollArea, QWidget

from config_manager import get_lang
from core.winapi import exclude_from_capture
from .overlay import to_logical
from .widgets import button, label, row_layout

WIDTH = 460


class QuickCard(QWidget):
    def __init__(self, region, screen, on_save=None):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.NoDropShadowWindowHint)
        self._focused = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.area, self.room = to_logical(region['left'], region['top'], region['width'], region['height'], screen), screen.geometry()
        self.text = label(get_lang('quick_working'), px=17, weight=600, wrap=True)
        self.source = label('', 'muted', 13, wrap=True)
        self.source.hide()
        for item in (self.text, self.source):
            item.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy = button(get_lang('history_copy'), self._copy, name='copy')
        self.copy.hide()
        self.save = button(get_lang('profiles_save'), on_save, 'primary', 'plus')
        self.save.setVisible(False)
        self._savable = bool(on_save)
        inner = QWidget(objectName='plain')
        inner.setLayout(row_layout(self.text, self.source, vertical=True, spacing=8, margins=(0, 0, 6, 0)))
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setWidget(inner)
        self.scroll.viewport().setAutoFillBackground(False)
        inner.setAutoFillBackground(False)  # setWidget açar; kartın rengi görünsün
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.frame = QFrame(objectName='card')
        self.frame.setLayout(row_layout(self.scroll, row_layout(None, self.copy, self.save), vertical=True, spacing=10, margins=(18, 16, 14, 14)))
        self.setLayout(row_layout(self.frame))
        self._fit()
        self.show()
        exclude_from_capture(int(self.winId()))
        QTimer.singleShot(200, self, self._focus)  # ana pencere yeniden açılıyorsa önce o yerleşsin

    def _focus(self):
        self.raise_()
        self.activateWindow()
        self._focused = True

    def event(self, event):
        if event.type() == QEvent.Type.WindowDeactivate and self._focused:
            self.close()
        return super().event(event)

    def show_result(self, text, source=''):
        self.text.setText(text)
        self.source.setText(source)
        self.source.setVisible(bool(source))
        self.copy.setVisible(bool(source))
        self.save.setVisible(bool(source) and self._savable)
        self._fit()

    def _fit(self):
        width = min(max(WIDTH, self.area.width()), 720, self.room.width() - 24)
        # Satırlar doğrudan ölçülür: düzen, yeni görünen satırı hemen hesaba katmıyor
        shown = [item for item in (self.text, self.source) if not item.isHidden()]
        height = sum(item.heightForWidth(width - 38) for item in shown) + 8 * (len(shown) - 1)
        limit = self.room.height() // 2
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if height > limit else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.widget().setFixedHeight(height)  # verilmezse metni dar varsayıp fazla yer ayırıyor
        self.scroll.setFixedHeight(min(height, limit))
        self.setFixedWidth(width)
        for part in (self.frame, self):  # adjustSize kartı küçültmüyor
            part.layout().activate()
        self.setFixedHeight(self.sizeHint().height())
        x = self.area.center().x() - width // 2
        y = self.area.bottom() + 10
        if y + self.height() > self.room.bottom():
            y = self.area.top() - self.height() - 10
        self.move(max(self.room.left() + 12, min(x, self.room.right() - width - 12)),
                  max(self.room.top() + 12, min(y, self.room.bottom() - self.height() - 12)))

    def _copy(self):
        QApplication.clipboard().setText(self.text.text())
        self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
