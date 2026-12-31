"""Çeviri geçmişi: arama, kopyalama, dışa aktarma."""
from PySide6.QtCore import QAbstractListModel, QModelIndex, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QLineEdit, QListView, QStyle, QStyledItemDelegate,
                               QWidget)

from config_manager import SETTINGS, get_lang
from .form import Page
from .home import paint_pair
from .theme import C
from .widgets import Card, Confirm, button, label, row_layout


class _Model(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and index.isValid():
            entry = self.rows[index.row()]
            return f'{entry.translation}\n{entry.source}'
        return None

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class _Painter(QStyledItemDelegate):
    def sizeHint(self, _option, _index):
        return QSize(200, 58)

    def paint(self, p, option, index):
        area = QRectF(option.rect)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        state = option.state
        if state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(C.accent_soft if state & QStyle.StateFlag.State_Selected else C.raised))
            p.drawRoundedRect(area.adjusted(5, 2, -5, -2), 8, 8)
        paint_pair(p, area, index.model().rows[index.row()])
        p.restore()


class HistoryPage(Page):
    title = 'nav_history'
    empty_text = 'history_empty'
    search_text = 'history_search'

    @property
    def store(self):
        return self.app.history

    def build(self):
        self._state = None
        self._timer = QTimer(self, interval=700)
        self._timer.timeout.connect(self.reload)
        self.query = QLineEdit(placeholderText=get_lang(self.search_text), clearButtonEnabled=True)
        self.query.textChanged.connect(lambda _t: self.reload(force=True))
        self.copy_button = button(get_lang('history_copy'), self.copy, name='copy')
        self.export_button = button(get_lang('settings_button_export'), self.export, name='export')
        self.clear_button = button('', self.clear, 'ghost', 'trash')
        self.clear_button.setToolTip(get_lang('history_clear'))
        bar = row_layout()
        bar.addWidget(self.query, 1)
        for b in (self.copy_button, self.export_button, self.clear_button):
            bar.addWidget(b)
        self.pinned.addLayout(bar)

        self.model = _Model()
        self.view = QListView(objectName='history')
        self.view.setModel(self.model)
        self.view.setItemDelegate(_Painter(self.view))
        self.view.setMouseTracking(True)
        self.view.setUniformItemSizes(True)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.doubleClicked.connect(lambda _i: self.copy())
        self.view.selectionModel().selectionChanged.connect(lambda *_: self._buttons())
        QShortcut(QKeySequence.StandardKey.Copy, self.view, self.copy, context=Qt.ShortcutContext.WidgetShortcut)
        self.empty = label('', 'faint', 14)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card = Card()
        card.column.setContentsMargins(1, 6, 4, 6)
        card.column.addWidget(self.view, 1)
        card.column.addWidget(self.empty, 1)
        # Liste kendi içinde kayar; sayfanın kaydırma alanı burada gereksizdir
        self.scroll.hide()
        holder = QWidget()
        holder.setLayout(row_layout(card, vertical=True, margins=(36, 0, 36, 30)))
        self.wide.append(holder.layout())
        self.layout().addWidget(holder, 1)
        self.reload(force=True)

    def shown(self):
        self.scroll.hide()
        self._timer.start()
        self.reload()

    def left(self):
        self._timer.stop()

    def refresh(self):
        self.reload(force=True)

    def reload(self, force=False):
        entries = self.store.entries()
        state = (len(entries), entries[-1].start if entries else 0, entries[-1].translation if entries else '')
        if state == self._state and not force:
            return
        self._state = state
        query = self.query.text().casefold()
        # En yenisi üstte; seçim, yeni satır gelince korunur
        chosen = {id(self.model.rows[i.row()]) for i in self.view.selectionModel().selectedIndexes()}
        rows = [e for e in reversed(entries) if query in e.source.casefold() or query in e.translation.casefold()]
        self.model.replace(rows)
        for i, entry in enumerate(rows):
            if id(entry) in chosen:
                self.view.selectionModel().select(self.model.index(i), self.view.selectionModel().SelectionFlag.Select)
        self.view.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.empty.setText(get_lang('history_no_match' if entries else self.empty_text))
        self._buttons()

    def _buttons(self):
        self.copy_button.setEnabled(self.view.selectionModel().hasSelection())
        self.export_button.setEnabled(bool(self.model.rows))
        self.clear_button.setEnabled(bool(self.model.rows))

    def copy(self):
        rows = sorted(i.row() for i in self.view.selectionModel().selectedIndexes())
        if rows:
            QApplication.clipboard().setText('\n\n'.join(
                f'{self.model.rows[r].source}\n{self.model.rows[r].translation}' for r in reversed(rows)))
            self.app.toast(get_lang('history_copied'))

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, get_lang('history_export'), 'altyazi.srt', 'SRT (*.srt);;TXT (*.txt);;CSV (*.csv)')
        if path:
            try:
                self.app.toast(get_lang('history_exported', count=self.app.history.export(path, SETTINGS['ceviri_omru'])))
            except OSError as e:
                self.app.toast(str(e))

    def clear(self):
        def accept():
            self.app.history.clear()
            self.reload(force=True)
        Confirm(self.window(), get_lang('history_clear_confirm'), '', get_lang('history_clear'), accept)


class WordsPage(HistoryPage):
    """Kaydedilen kelimeler. Çöp düğmesi yalnızca seçilenleri siler."""
    title = 'nav_words'
    empty_text = 'words_empty'
    search_text = 'words_search'

    @property
    def store(self):
        return self.app.words

    def build(self):
        self.pinned.addWidget(label(get_lang('words_hint'), 'muted', 13, wrap=True))
        super().build()
        self.export_button.setText(get_lang('words_anki'))
        self.clear_button.setToolTip(get_lang('profiles_delete'))

    def _buttons(self):
        super()._buttons()
        self.clear_button.setEnabled(self.view.selectionModel().hasSelection())

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, get_lang('words_anki'), 'kelimeler.txt', 'Anki (*.txt)')
        if path:
            try:
                self.app.toast(get_lang('history_exported', count=self.store.export(path)))
            except OSError as e:
                self.app.toast(str(e))

    def clear(self):
        chosen = [self.model.rows[i.row()] for i in self.view.selectionModel().selectedIndexes()]

        def accept():
            self.store.remove(chosen)
            self.reload(force=True)
        Confirm(self.window(), get_lang('words_delete_confirm', count=len(chosen)), '', get_lang('profiles_delete'), accept)
