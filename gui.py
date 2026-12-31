"""Arayüz yöneticisi: pencereyi, katmanı ve tepsi simgesini iş akışına bağlar.

Qt yalnızca ana iş parçacığında çalışır; diğer iş parçacıkları `post` ile olay bırakır (Qt sinyali kuyruğa alır).
"""
import logging
import os
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

import config_manager as cfg
from config_manager import SETTINGS, get_lang
from core.imaging import region_valid
from core.languages import installed_languages
from core.logs import set_verbose
from ui.icons import logo_icon
from ui.overlay import RegionIndicator, TranslationOverlay
from ui.selector import AreaSelector
from ui.theme import apply_theme
from ui.window import MainWindow

log = logging.getLogger('sfe.arayuz')
SAVE_DELAY = 250   # kaydırıcı sürüklenirken her adımda diske yazılmaz (ms)
ERROR_REPEAT = 10  # aynı hata bu süre içinde yeniden gösterilmez (s)
# Yalnızca görünümü etkileyenler: değişince okunan metin ve bağlam sıfırlanmaz
LOOK_KEYS = {k for k, f in cfg.SCHEMA.items() if f.section in ('Arayuz', 'Kisayollar')} - {
    'kontrol_araligi', 'kaynak_metin_benzerlik_esigi', 'akilli_benzerlik', 'kaynak_metin_min_uzunluk'}
LOOK_KEYS |= {'tema', 'arayuz_dili', 'gecmis_boyutu', 'ayrintili_gunluk', 'baslangicta_baslat', 'tepside_baslat', 'anahtari_koru'}


class Tray(QSystemTrayIcon):
    def __init__(self, app):
        self.images = {True: logo_icon(False), False: logo_icon(True)}
        super().__init__(self.images[True])
        self.app = app
        self.menu = QMenu()
        self.menu.setWindowFlags(self.menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        self.menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setContextMenu(self.menu)
        self.menu.aboutToShow.connect(self.fill)
        self.activated.connect(self._clicked)
        self.fill()

    def _clicked(self, reason):
        if reason in (self.ActivationReason.Trigger, self.ActivationReason.DoubleClick):
            self.app.show_window()

    def _submenu(self, title):
        sub = self.menu.addMenu(title)
        sub.setWindowFlags(sub.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        sub.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        return sub

    def fill(self):
        app, m = self.app, self.menu
        m.clear()
        for child in m.findChildren(QMenu):
            child.deleteLater()
        m.addAction(get_lang('menu_open'), app.show_window)
        m.addSeparator()
        m.addAction(get_lang('menu_resume' if app.pipeline.paused else 'menu_pause'), app.toggle_pause)
        m.addAction(get_lang('menu_translate_once'), app.translate_once)
        m.addAction(get_lang('menu_select_area'), app.select_area)
        m.addAction(get_lang('menu_show_overlay' if app.overlay.hidden else 'menu_hide_overlay'), app.toggle_overlay)
        m.addSeparator()
        targets = self._submenu(get_lang('menu_target_language'))
        group = QActionGroup(targets)
        for name, code in cfg.SUPPORTED_TARGET_LANGUAGES.items():
            action = targets.addAction(name, lambda c=code: app.change({'hedef_dil': c}))
            action.setCheckable(True)
            action.setChecked(SETTINGS['hedef_dil'] == code)
            group.addAction(action)
        names = cfg.list_profiles()
        if names:
            profiles = self._submenu(get_lang('menu_profiles'))
            for name in names:
                profiles.addAction(name, lambda n=name: app.load_profile(n))
        m.addAction(get_lang('menu_settings'), app.open_settings)
        m.addSeparator()
        m.addAction(get_lang('menu_exit'), app.quit)

    def refresh(self):
        paused = self.app.pipeline.paused
        self.setIcon(self.images[paused])
        self.setToolTip(f"{get_lang('app_title')} – {get_lang('state_paused' if paused else 'state_running')}"[:127])


class GuiManager(QObject):
    event = Signal(dict)

    def __init__(self, pipeline, reader, translator, history, hotkeys):
        super().__init__()
        self.pipeline = pipeline
        self.reader = reader
        self.translator = translator
        self.history = history
        self.hotkeys = hotkeys
        self.qt = QApplication.instance()
        self.qt.setQuitOnLastWindowClosed(False)
        self.qt.setWindowIcon(logo_icon())
        apply_theme(self.qt, SETTINGS['tema'])
        self.indicator = RegionIndicator()
        self.overlay = TranslationOverlay()
        self._before = None      # henüz kaydedilmemiş değişikliklerden önceki ayarlar
        self._save = QTimer(self, singleShot=True, interval=SAVE_DELAY)
        self._save.timeout.connect(self.flush)
        self._errors = {}
        self._selector = None
        self._told_tray = False
        self.last_event = None   # ekrandaki son çeviri (panel için)
        self.window = MainWindow(self)
        self.tray = Tray(self)
        self.refresh_tray()
        self.tray.show()
        self.event.connect(self._handle, Qt.ConnectionType.QueuedConnection)
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_theme)
        self.qt.screenAdded.connect(lambda _s: self._screens_changed())
        self.qt.screenRemoved.connect(lambda _s: self._screens_changed())

    def post(self, event):
        """Her iş parçacığından çağrılabilir."""
        self.event.emit(event)

    def run(self):
        self.qt.exec()

    def _handle(self, event):
        try:
            self.handle(event)
        except Exception:
            log.exception('Olay işlenemedi: %s', event.get('type'))

    def handle(self, event):
        kind = event['type']
        if kind == 'ceviri':
            self.overlay.add(event['text'], event['source'], event['replace'])
            self.window.pages['home'].on_translation(event)
        elif kind == 'canli':
            self.overlay.keep_alive()
        elif kind == 'durum':
            self.indicator.set_active(not event['paused'])
            if event['paused']:
                self.overlay.clear()
            self.window.pages['home'].update_state()
            self.window.run.update()
            self.refresh_tray()
        elif kind == 'hata':
            self._show_error(event['kind'], get_lang('translation_error_' + event['kind']))
        elif kind == 'ocr_hatasi':
            self._ocr_error(event['kind'])
        elif kind == 'komut':
            getattr(self, event['name'])(*event.get('args', ()))

    # --- Pencere ---

    def show_window(self):
        w = self.window
        w.setWindowState(w.windowState() & ~Qt.WindowState.WindowMinimized)
        w.show()
        w.raise_()
        w.activateWindow()

    def show_page(self, name):
        self.window.go(name)
        self.show_window()

    def open_settings(self):
        self.show_page('translation' if self.window.current in ('home', 'history') else self.window.current)

    def open_history(self):
        self.show_page('history')

    def open_setup(self):
        self.window.show_setup()
        self.show_window()

    def window_closed(self):
        """Pencere kapanınca program tepside çalışmayı sürdürür; bu bir kez söylenir."""
        if self.window.setup and not region_valid(SETTINGS):
            self.quit()
            return
        self.window.hide()
        if not self._told_tray:
            self._told_tray = True
            self.tray.showMessage('SFE', get_lang('tray_minimized'), self.tray.icon(), 3000)

    def toast(self, text):
        self.window.toast.show_text(text)

    def refresh_tray(self):
        self.tray.refresh()

    def installed_languages(self):
        return installed_languages(SETTINGS['tesseract_yolu'], cfg.DATA_DIR)

    # --- Komutlar (tepsi menüsü ve kısayollar) ---

    def toggle_pause(self):
        if self.pipeline.paused and not region_valid(SETTINGS):
            self.select_area()  # bölge yokken başlatmak anlamsız: önce bölge seçtir
            return
        self.pipeline.set_paused(not self.pipeline.paused)

    def translate_once(self):
        if region_valid(SETTINGS):
            self.pipeline.translate_once()
        else:
            self.select_area()

    def toggle_overlay(self):
        self.overlay.set_hidden(not self.overlay.hidden)

    def select_area(self):
        if self._selector:
            return
        self.pipeline.hold(True)
        self.indicator.hide()
        self.overlay.clear()
        first_region = not region_valid(SETTINGS)
        window_was_open = self.window.isVisible() and not self.window.isMinimized()
        if window_was_open:
            self.window.hide()  # altyazıyı örtmesin

        def done(region):
            self._selector = None
            if region:
                SETTINGS.update(region)
                cfg.save_settings()
            self.pipeline.hold(False)
            if region and first_region and SETTINGS['baslangicta_baslat']:
                self.pipeline.set_paused(False)
            self.indicator.set_active(not self.pipeline.paused)
            self.window.pages['home'].update_state()
            if window_was_open:
                self.window.go(self.window.current)
                self.show_window()
        self._selector = AreaSelector(done)

    def finish_setup(self, values):
        self.window.setup = None
        self.change(values)
        self.flush()
        self.window.refresh()
        self.window.go('home')
        if not region_valid(SETTINGS):
            self.select_area()

    def quit(self):
        self.flush()
        self.pipeline.stop()
        self.tray.hide()
        self.qt.quit()

    # --- Ayarlar: değişiklik hemen geçerlidir, diske kısa bir gecikmeyle yazılır ---

    def change(self, values, source=None):
        """source: değişikliğin yapıldığı sayfa; oradaki alan zaten yeni değeri gösterir."""
        values = {k: cfg.coerce(k, v) for k, v in values.items()}
        values = {k: v for k, v in values.items() if v != SETTINGS[k]}
        if not values:
            return
        if self._before is None:
            self._before = dict(SETTINGS)
        SETTINGS.update(values)
        self.window.settings_changed(set(values), source)
        self._save.start()

    def flush(self):
        self._save.stop()
        old, self._before = self._before, None
        if old is None:
            return
        try:
            cfg.save_settings()
        except OSError as e:
            log.error('Ayarlar kaydedilemedi: %s', e)
            self.toast(str(e))
        self.apply_settings(old)

    def replace_settings(self, action, success='', failure=''):
        """İçe aktarma, sıfırlama ve profil: bütün ayarlar birden değişir."""
        self.flush()
        old = dict(SETTINGS)
        ok, error = action()
        if ok:
            self.apply_settings(old)
            self.window.refresh()
        self.toast(get_lang(success) if ok else get_lang(failure, error=error))

    def load_profile(self, name):
        def load():
            try:
                cfg.load_profile(name)
                return True, None
            except (OSError, ValueError) as e:
                return False, e
        self.flush()
        old = dict(SETTINGS)
        ok, error = load()
        if ok:
            self.apply_settings(old)
            self.window.refresh()
        self.toast(get_lang('profiles_loaded', name=name) if ok else str(error))

    def apply_settings(self, old):
        changed = {k for k in SETTINGS if SETTINGS[k] != old.get(k)}
        if not changed:
            return
        log.info('Değişen ayarlar: %s', ', '.join(sorted(changed)))
        if 'arayuz_dili' in changed:
            cfg.load_interface_language(SETTINGS['arayuz_dili'])
        if 'tema' in changed:
            apply_theme(self.qt, SETTINGS['tema'])
        if changed & {'arayuz_dili', 'tema'}:
            setup = self.window.setup is not None
            self.window.build()
            if setup:
                self.window.show_setup()
        if 'ayrintili_gunluk' in changed:
            set_verbose(SETTINGS['ayrintili_gunluk'])
        if changed & {'onbellek_boyutu', 'onbellek_diskte'}:
            self.translator.cache.configure(SETTINGS['onbellek_boyutu'], cache_path())
        if 'gecmis_boyutu' in changed:
            self.history.resize(SETTINGS['gecmis_boyutu'])
        if changed & set(cfg.HOTKEY_KEYS) and not self.window.pages['hotkeys'].busy:
            self.suspend_hotkeys(False)
        if changed & {'api_anahtari', 'ceviri_servis', 'yedek_servis', 'libretranslate_adresi', 'hedef_dil', 'kaynak_dil'}:
            self.translator.reset()
        if changed - LOOK_KEYS:
            self._errors.clear()
            self.pipeline.reset()
        self.overlay.apply_settings()
        self.indicator.set_active(not self.pipeline.paused)
        self.window.guard()
        self.refresh_tray()

    def _system_theme(self, _scheme):
        if SETTINGS['tema'] == 'sistem':
            apply_theme(self.qt, 'sistem')
            self.window.build()

    def _screens_changed(self):
        self.overlay.apply_settings()
        self.indicator.refresh()

    def suspend_hotkeys(self, suspended):
        if suspended:
            self.hotkeys.unregister()
            return
        failed = self.hotkeys.register()
        if failed:
            self.toast(get_lang('error_hotkey_register', keys=', '.join(failed)))

    # --- Hatalar ---

    def _show_error(self, kind, text):
        now = time.monotonic()
        if now - self._errors.get(kind, -ERROR_REPEAT) >= ERROR_REPEAT:
            self._errors[kind] = now
            self.overlay.add(f'[{text}]', life=4)

    def _ocr_error(self, kind):
        """Panelde ne yapılacağını söyleyen bir uyarı çıkar; pencere kapalıysa açılır."""
        self.window.pages['home'].update_state()
        self.show_page('home')
        if kind not in ('yol', 'dil'):
            self.toast(get_lang('ocr_error_' + kind))


def cache_path():
    return os.path.join(cfg.DATA_DIR, 'ceviri_onbellek.db') if SETTINGS['onbellek_diskte'] else None
