"""Ana pencere: kenar çubuğu, sayfalar, bildirim. """
from PySide6.QtCore import QCoreApplication, QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QHBoxLayout, QLabel, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

import config_manager as cfg
from config_manager import SETTINGS, get_lang
from core.winapi import exclude_from_capture
from .files import FilePage
from .frame import FramelessWindow
from .history import HistoryPage, WordsPage
from .home import HomePage
from .icons import logo_pixmap, pixmap
from .overlay import intersects
from .pages import AppearancePage, CorrectionsPage, GeneralPage, HotkeysPage, ProfilesPage, ReadingPage, TranslationPage
from .sound import SoundPage
from .setup import SetupPage
from .theme import C, font
from .widgets import Toast, draw_keys, label

PAGES = (('home', HomePage), ('history', HistoryPage), ('words', WordsPage), ('file', FilePage), None, ('translation', TranslationPage), ('reading', ReadingPage), ('sound', SoundPage),
         ('appearance', AppearancePage), ('hotkeys', HotkeysPage), ('corrections', CorrectionsPage), ('profiles', ProfilesPage), None,
         ('general', GeneralPage))
ICONS = {'translation': 'translate', 'file': 'subtitles'}
NAMES = {'history': 'nav_history'}


class NavItem(QAbstractButton):
    def __init__(self, text, icon):
        super().__init__()
        self.setText(text)
        self.icon_name = icon
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(38)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(text)

    def sizeHint(self):
        return QSize(190, 38)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        p.setPen(Qt.PenStyle.NoPen)
        fill = C.accent_soft if self.hasFocus() else C.selected if on else C.hovered if self.underMouse() else None
        p.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        p.drawPixmap(12, 10, pixmap(self.icon_name, C.accent_text if on else C.muted))
        p.setPen(QColor(C.text if on or self.underMouse() else C.muted))
        p.setFont(font(14, 600 if on else 400))
        text = p.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width() - 50)
        p.drawText(QRectF(42, 0, self.width() - 48, self.height()), Qt.AlignmentFlag.AlignVCenter, text)

    def enterEvent(self, _event):
        self.update()

    def leaveEvent(self, _event):
        self.update()


class RunButton(QAbstractButton):
    """Her sayfadan görünen durum ve başlat/duraklat düğmesi."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(54)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.clicked.connect(lambda: app.toggle_pause())

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        running = not self.app.pipeline.paused
        area = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C.accent_soft if running or self.hasFocus() else C.raised if self.underMouse() else C.surface))
        p.drawRoundedRect(area, 10, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C.accent if running else C.raised))
        p.drawEllipse(QPointF(27, self.height() / 2), 14, 14)
        p.drawPixmap(18, self.height() // 2 - 9, pixmap('pause' if running else 'play', C.accent_ink if running else C.text))
        key = SETTINGS['durdur_devam_et']
        room = 40 if key and len(key) < 4 else 0
        p.setPen(QColor(C.text))
        p.setFont(font(13, 600))
        text = p.fontMetrics().elidedText(get_lang('home_running' if running else 'home_paused'), Qt.TextElideMode.ElideRight,
                                          self.width() - 60 - room)
        p.drawText(QRectF(51, 0, self.width() - 58, self.height()), Qt.AlignmentFlag.AlignVCenter, text)
        if room:
            draw_keys(p, key, QRectF(self.width() - 50, 0, 40, self.height()), 1.0)

    def enterEvent(self, _event):
        self.update()

    def leaveEvent(self, _event):
        self.update()


class Pages(dict):
    """Sayfalar ilk gerektiklerinde kurulur; pencere böylece hemen açılır ve tema anında değişir."""

    def __init__(self, create):
        super().__init__()
        self._create = create

    def __missing__(self, name):
        page = self[name] = self._create(name)
        return page


class MainWindow(FramelessWindow):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.root = QStackedWidget(self)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.root)
        self.toast = Toast(self)
        self.pages, self.current, self.setup = Pages(self._create), 'home', None
        self._excluded = False
        self.setMinimumSize(940, 660)
        self.resize(1040, 780)
        QShortcut(QKeySequence('Ctrl+F'), self, self._search)
        self.build()

    # --- Kurulum: dil ya da tema değişince baştan çizilir ---

    def _create(self, name):
        page = next(entry[1] for entry in PAGES if entry and entry[0] == name)(self.app)
        self.stack.addWidget(page)
        return page

    def clear(self):
        for page in self.pages.values():
            page.left()
        while self.root.count():
            old = self.root.widget(0)
            self.root.removeWidget(old)
            old.deleteLater()
            QCoreApplication.sendPostedEvents(old, QEvent.Type.DeferredDelete)
        self.pages.clear()
        self.setup = None

    def build(self):
        self.clear()
        self.setWindowTitle(cfg.APP_NAME)
        shell = QWidget()
        side = QWidget(objectName='side')
        side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        side.setFixedWidth(222)
        column = QVBoxLayout(side)
        column.setContentsMargins(14, 16, 14, 14)
        column.setSpacing(2)
        logo = QLabel()
        logo.setPixmap(logo_pixmap(26, ratio=self.devicePixelRatioF()))
        brand = QHBoxLayout()
        brand.setContentsMargins(8, 0, 0, 18)
        brand.setSpacing(10)
        brand.addWidget(logo)
        brand.addWidget(label('SFE', px=17, weight=700, display=True), 1)
        column.addLayout(brand)
        self.stack = QStackedWidget()
        self.group = QButtonGroup(self)
        self.nav = {}
        for entry in PAGES:
            if entry is None:
                column.addSpacing(14)
                continue
            name, factory = entry
            item = self.nav[name] = NavItem(get_lang(NAMES.get(name, factory.title)), ICONS.get(name, name))
            self.group.addButton(item)
            item.clicked.connect(lambda _=False, n=name: self.go(n))
            column.addWidget(item)
        column.addStretch(1)
        self.run = RunButton(self.app)
        column.addWidget(self.run)
        layout = QHBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(side)
        layout.addWidget(self.stack, 1)
        self.root.addWidget(shell)
        self.go(self.current)
        self.buttons.raise_()
        self.setFocus()

    def show_setup(self):
        if self.setup:
            self.root.removeWidget(self.setup)
            self.setup.deleteLater()
        self.setup = SetupPage(self.app)
        self.root.addWidget(self.setup)
        self.root.setCurrentWidget(self.setup)
        self.buttons.raise_()

    def go(self, name):
        if name != self.current and self.current in self.pages:
            self.pages[self.current].left()
        self.current = name
        self.nav[name].setChecked(True)
        self.stack.setCurrentWidget(self.pages[name])
        self.root.setCurrentIndex(0)
        if self.isVisible():
            self.pages[name].shown()

    def page(self):
        return self.pages[self.current]

    def _search(self):
        self.go('history')
        self.pages['history'].query.setFocus()

    def refresh(self):
        for page in self.pages.values():
            page.refresh()
        self.run.update()

    def settings_changed(self, keys, source=None):
        """Değişen ayara bağlı satırları gösterir/gizler; aynı ayarı gösteren diğer sayfaları eşitler."""
        for page in self.pages.values():
            for key in keys & page.fields.keys():
                if page is not source:
                    page.fields[key](SETTINGS[key])
            if hasattr(page, 'changed'):
                page.changed(keys)
        self.run.update()

    # --- Pencere olayları ---

    def showEvent(self, event):
        super().showEvent(event)
        if not self.setup:
            self.page().shown()
        self.guard()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.page().left()

    def closeEvent(self, event):
        event.ignore()
        self.app.window_closed()

    def moveEvent(self, event):
        super().moveEvent(event)
        self.guard()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.toast.place()
        self.guard()

    def guard(self):
        """Pencere altyazı alanının üstüne gelirse program kendi arayüzünü okumasın."""
        if not self.isVisible():
            return
        g, screen = self.frameGeometry(), self.screen()
        ratio, origin = screen.devicePixelRatio(), screen.geometry().topLeft()
        over = intersects(origin.x() + (g.x() - origin.x()) * ratio, origin.y() + (g.y() - origin.y()) * ratio,
                          g.width() * ratio, g.height() * ratio, SETTINGS)
        if bool(over) != self._excluded:
            exclude_from_capture(int(self.winId()), bool(over))
            self._excluded = bool(over)
