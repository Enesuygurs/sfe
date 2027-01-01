"""Arayüz yöneticisi: pencereyi, katmanı ve tepsi simgesini iş akışına bağlar.

Qt yalnızca ana iş parçacığında çalışır; diğer iş parçacıkları `post` ile olay bırakır (Qt sinyali kuyruğa alır).
"""
import logging
import os
import time
from collections import ChainMap

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QActionGroup, QCursor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

import config_manager as cfg
from config_manager import SETTINGS, extra_regions, get_lang, pack_regions
from core import capture, finder, listen, rapid
from core.imaging import region_valid
from core.languages import SOURCE_LANGUAGES, download_language, installed_languages
from core.ocr import OcrError, Reader
from core.pipeline import Pipeline
from core.speech import Speaker
from core.textutil import apply_rules, parse_rules
from core.translate import TranslationError
from core.languages import same_language
from core.update import newer_release
from core.winapi import exclusive_fullscreen, foreground_exe
from core.words import WordBook
from ui.icons import logo_icon
from ui.pages import Worker
from ui.overlay import TranslationOverlay, monitor_for, monitors, screen_for
from ui.quick import QuickCard
from ui.selector import AreaSelector
from ui.theme import apply_theme
from ui.window import MainWindow

log = logging.getLogger('sfe.arayuz')
SAVE_DELAY = 250   # kaydırıcı sürüklenirken her adımda diske yazılmaz (ms)
WATCH_INTERVAL = 1500    # öndeki program ve tam ekran denetimi (ms)
QUOTA_INTERVAL = 300     # DeepL kotası en çok bu sıklıkta sorulur (s)
ERROR_REPEAT = 10  # aynı hata bu süre içinde yeniden gösterilmez (s)
# Yalnızca görünümü etkileyenler: değişince okunan metin ve bağlam sıfırlanmaz
LOOK_KEYS = {k for k, f in cfg.SCHEMA.items() if f.section in ('Arayuz', 'Kisayollar', 'Ses')} - {
    'kontrol_araligi', 'kaynak_metin_benzerlik_esigi', 'akilli_benzerlik', 'kaynak_metin_min_uzunluk'}
LOOK_KEYS |= {'tema', 'arayuz_dili', 'gecmis_boyutu', 'baslangicta_baslat', 'tepside_baslat', 'anahtari_koru',
              'otomatik_profil', 'guncelleme_denetle'}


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
        m.addAction(get_lang('settings_hotkey_quick'), app.translate_spot)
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
        self.setToolTip(f"{cfg.APP_NAME} – {get_lang('state_paused' if paused else 'state_running')}"[:127])


class ExtraArea:
    """Asıl altyazının yanında okunan alan: kendi taraması, okuyucusu ve çeviri kutusu vardır; ayarlar ortaktır."""

    def __init__(self, app, number, region):
        self.region = region
        place = SETTINGS['konum_modu']
        self.settings = ChainMap({**region, 'isleme_modu': 'otomatik', 'konum_modu': 'bolge_ustu' if place == 'serbest' else place}, SETTINGS)
        self.reader = Reader(cfg.DATA_DIR)
        self.overlay = TranslationOverlay(self.settings)
        self.pipeline = Pipeline(self.settings, self.reader, app.translator, app.history,
                                 lambda event: app.post({**event, 'area': number}), channel=number)
        self.pipeline.start()

    def set_paused(self, paused):
        self.pipeline.set_paused(paused)
        if paused:
            self.overlay.clear()

    def close(self):
        self.pipeline.stop()
        self.overlay.clear()
        self.reader.close()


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
        self.overlay = TranslationOverlay()
        self.areas = []          # ek alanlar
        self._quick = None
        self.speaker = Speaker()
        self.words = WordBook(os.path.join(cfg.DATA_DIR, 'kelimeler.json'))
        self.listener = listen.Listener(cfg.DATA_DIR, pipeline.submit_text, lambda: self.post({'type': 'dinleme_hatasi'}),
                                        muted=lambda: self.speaker.speaking)
        self.finder = finder.AutoArea(capture.grab, lambda region: self.post({'type': 'alan', 'region': region}),
                                      lambda: pipeline.last_text, finder.AreaMemory(os.path.join(cfg.DATA_DIR, 'altyazi_alanlari.json')),
                                      lambda: SETTINGS['kaynak_dil'])
        pipeline.in_place = self.finder.in_place
        self._before = None      # henüz kaydedilmemiş değişikliklerden önceki ayarlar
        self._save = QTimer(self, singleShot=True, interval=SAVE_DELAY)
        self._save.timeout.connect(self.flush)
        self._errors = {}
        self._selector = None
        self._told_tray = False
        self._detected = ''      # kendiliğinden geçilen altyazı dili
        self._fetching = ''      # okuma verisi inen dil
        self.last_event = None   # ekrandaki son çeviri (panel için)
        self.file_job = None     # çevrilen altyazı dosyası; pencere yeniden çizilse de sürer
        self.notice = None       # panelde gösterilecek uyarı: (metin, düğme, işlev)
        self.quota = None        # DeepL: (kullanılan, sınır)
        self._quota_time = -QUOTA_INTERVAL
        self._game = ''          # en son profili yüklenen oyun
        self._told_fullscreen = False
        self._watch = QTimer(self, interval=WATCH_INTERVAL)
        self._watch.timeout.connect(self.watch)
        capture.set_method(SETTINGS['yakalama'])
        self.window = MainWindow(self)
        self.tray = Tray(self)
        self.refresh_tray()
        self.tray.show()
        self._areas_changed()
        self.event.connect(self._handle, Qt.ConnectionType.QueuedConnection)
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._system_theme)
        self.qt.screenAdded.connect(lambda _s: self._screens_changed())
        self.qt.screenRemoved.connect(lambda _s: self._screens_changed())

    def post(self, event):
        """Her iş parçacığından çağrılabilir."""
        self.event.emit(event)

    def run(self):
        self._watch.start()
        if SETTINGS['guncelleme_denetle']:
            self.check_update()
        self.qt.exec()

    # --- Arka plan denetimleri ---

    def watch(self):
        """Bağlı oyun öne gelince profilini yükler; ekranı tek başına kullanan oyunda bir kez uyarır."""
        if SETTINGS['otomatik_profil']:
            exe = foreground_exe()
            games = cfg.profile_games() if exe and exe != self._game else {}
            if exe in games:
                self._game = exe  # oyuna geri dönünce elle yapılan değişiklikler ezilmesin
                log.info('Oyunun profili yükleniyor')
                self.load_profile(games[exe])
        if not self._told_fullscreen and not self.pipeline.paused and exclusive_fullscreen():
            self._told_fullscreen = True
            self.warn('tam_ekran')

    def language_found(self, lang):
        """Altyazının dili seçili olandan farklı çıktı: gerekirse okuma verisi indirilir, sonra o dile geçilir."""
        name = SOURCE_LANGUAGES[lang][0]
        before = SETTINGS['kaynak_dil']

        def switch():
            if SETTINGS['otomatik_dil'] and SETTINGS['kaynak_dil'] == before:  # kullanıcı bu arada değiştirmiş olabilir
                self._detected = lang
                self.change({'kaynak_dil': lang})
                self.flush()
                self.toast(get_lang('language_detected', name=name))

        def done(result):
            if isinstance(result, Exception):
                self.pipeline.languages.rejected.add(lang)  # her satırda yeniden denenmesin
                self.toast(get_lang('download_failed', error=type(result).__name__))
            else:
                switch()
        if lang == before:
            return
        if lang in self.installed_languages() or rapid.available(lang):
            switch()
        elif self._fetching != lang:
            self._fetching = lang
            self.toast(get_lang('download_running', name=name))

            def finished(result):
                self._fetching = ''
                done(result)
            Worker(self, lambda: download_language(lang, cfg.DATA_DIR), finished)

    def warn(self, kind):
        self.set_notice(get_lang('warn_' + kind), get_lang('dismiss'), None)
        self.tray.showMessage(cfg.APP_NAME, get_lang('warn_' + kind), self.tray.icon(), 6000)

    def set_notice(self, text, action, on_click):
        def click():
            self.notice = None
            if on_click:
                on_click()
            self.window.pages['home'].update_state()
        self.notice = (text, action, click)
        self.window.pages['home'].update_state()

    def check_update(self):
        def done(result):
            if isinstance(result, Exception):
                log.info('Sürüm denetlenemedi: %s', type(result).__name__)
            elif result:
                version, page = result
                self.set_notice(get_lang('update_available', version=version), get_lang('update_open'),
                                lambda: QDesktopServices.openUrl(QUrl(page)))
        Worker(self, lambda: newer_release(cfg.APP_VERSION), done)

    def refresh_quota(self, force=False):
        """DeepL kullanım bilgisi; sorgu kota harcamaz."""
        if SETTINGS['ceviri_servis'] != 'deepl' or not SETTINGS['api_anahtari']:
            return
        if not force and time.monotonic() - self._quota_time < QUOTA_INTERVAL:
            return
        self._quota_time = time.monotonic()
        settings = dict(SETTINGS)

        def done(result):
            if not isinstance(result, Exception) and result[1]:
                self.quota = result
                self.window.pages['home'].show_quota()
                self.window.pages['file'].update_state()
        Worker(self, lambda: self.translator.service('deepl', settings).usage(), done)

    def _handle(self, event):
        try:
            self.handle(event)
        except Exception:
            log.exception('Olay işlenemedi: %s', event.get('type'))

    def _areas_changed(self):
        for area in self.areas:
            area.close()
        self.areas = [ExtraArea(self, i, region) for i, region in enumerate(extra_regions(), 1)]
        for area in self.areas:
            area.set_paused(self.pipeline.paused)

    def _hold(self, on):
        for pipeline in (self.pipeline, *(a.pipeline for a in self.areas)):
            pipeline.hold(on)
        self.finder.hold(on)

    def _from_area(self, event):
        number, kind = event['area'], event['type']
        area = self.areas[number - 1] if number <= len(self.areas) else None
        if area and kind == 'ceviri':
            area.overlay.add(event['text'], event['source'], event['replace'], names=event.get('names', ()))
        elif area and kind == 'canli':
            area.overlay.keep_alive()
        elif area and kind == 'ortu':
            area.overlay.cover(event['box'], event['keep'])
        elif kind == 'hata':
            if area:
                area.overlay.uncover()
            self._show_error(event['kind'], get_lang('translation_error_' + event['kind']))

    def handle(self, event):
        kind = event['type']
        if event.get('area'):
            self._from_area(event)
            return
        if kind == 'ceviri':
            self.overlay.add(event['text'], event['source'], event['replace'], names=event.get('names', ()))
            self.window.pages['home'].on_translation(event)
            if SETTINGS['sesli_oku']:
                self.speaker.say(event.get('plain') or event['text'], SETTINGS)
        elif kind == 'canli':
            self.overlay.keep_alive()
        elif kind == 'ortu':
            self.overlay.cover(event['box'], event['keep'])
        elif kind == 'durum':
            if event['paused']:
                self.overlay.clear()
            for area in self.areas:
                area.set_paused(event['paused'])
            if event['paused'] and self.speaker.speaking:
                self.speaker.silence()
            self.update_listener()
            self.update_finder()
            self.window.pages['home'].update_state()
            self.window.run.update()
            self.refresh_tray()
        elif kind == 'hata':
            self.overlay.uncover()
            self._show_error(event['kind'], get_lang('translation_error_' + event['kind']))
        elif kind == 'ocr_hatasi':
            self._ocr_error(event['kind'])
        elif kind == 'dinleme_hatasi':
            self.pipeline.set_paused(True)
            self.set_notice(get_lang('listen_error'), get_lang('dismiss'), None)
        elif kind == 'uyari':
            self.warn(event['kind'])
        elif kind == 'dil':
            self.language_found(event['lang'])
        elif kind == 'alan':
            if self.finder.running and not self.pipeline.paused:  # bu arada durdurulmuş olabilir
                self._place_region(event['region'])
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
            self.tray.showMessage(cfg.APP_NAME, get_lang('tray_minimized'), self.tray.icon(), 3000)

    def toast(self, text):
        self.window.toast.show_text(text)

    def refresh_tray(self):
        self.tray.refresh()

    def installed_languages(self):
        return installed_languages(SETTINGS['tesseract_yolu'], cfg.DATA_DIR)

    # --- Komutlar (tepsi menüsü ve kısayollar) ---

    def can_run(self):
        """Çeviri başlatılabilir mi: altyazı alanı seçili, kendiliğinden bulunacak ya da ses dinleniyor."""
        return region_valid(SETTINGS) or self.auto_area() or SETTINGS['sesten_cevir']

    @staticmethod
    def auto_area():
        return SETTINGS['otomatik_alan'] and rapid.installed()

    def update_finder(self):
        """Altyazı alanı yalnızca çeviri sürerken aranır ve izlenir."""
        self.finder.stop()
        if not self.pipeline.paused and self.auto_area() and not SETTINGS['sesten_cevir']:
            self._place_region(None)
            self.finder.start()

    def _place_region(self, region):
        """Otomatik bulunan alan ayar değişikliği sayılmaz: diske yazılmaz, ayarları yeniden uygulatmaz."""
        region = region or dict(left=0, top=0, width=0, height=0)
        SETTINGS.update(region)
        if self._before is not None:
            self._before.update(region)
        self.pipeline.region_changed()
        self.window.pages['home'].update_state()

    def update_listener(self):
        """Dinleme yalnızca çeviri sürerken ve model kuruluyken açıktır."""
        model = SETTINGS['konusma_modeli']
        if self.pipeline.paused or not SETTINGS['sesten_cevir'] or not listen.installed(model, cfg.DATA_DIR):
            self.listener.stop()
        else:
            self.listener.start(model, SETTINGS['kaynak_dil'])

    def toggle_speech(self):
        self.change({'sesli_oku': not SETTINGS['sesli_oku']})

    def look_up(self, word, event):
        """Paneldeki altyazıda tıklanan kelimenin anlamını gösterir; istenirse deftere kaydeder."""
        found = {}

        def save():
            try:
                self.words.add(word, found['text'], event['source'], event['text'])
                self.toast(get_lang('words_saved', word=word))
            except OSError as e:
                self.toast(str(e))
            card.close()
        at = QCursor.pos()
        screen = QGuiApplication.screenAt(at) or QGuiApplication.primaryScreen()
        ratio, origin = screen.devicePixelRatio(), screen.geometry().topLeft()
        region = {'left': origin.x() + round((at.x() - origin.x()) * ratio), 'top': origin.y() + round((at.y() - origin.y()) * ratio),
                  'width': 1, 'height': 12}
        self._quick = card = QuickCard(region, screen, save)
        settings = dict(SETTINGS)

        def done(result):
            if self._quick is not card:
                return
            if isinstance(result, Exception):
                card.show_result(get_lang('translation_error_' + getattr(result, 'kind', 'servis')))
            else:
                found['text'] = result.text
                card.show_result(result.text, word)
        card.destroyed.connect(lambda *_: setattr(self, '_quick', None) if self._quick is card else None)
        Worker(self, lambda: self.translator.translate(word, settings, event['source']), done)

    def toggle_pause(self):
        if self.pipeline.paused and not self.can_run():
            self.select_area()  # bölge yokken başlatmak anlamsız: önce bölge seçtir
            return
        self.pipeline.set_paused(not self.pipeline.paused)

    def translate_once(self):
        if region_valid(SETTINGS):
            self.pipeline.translate_once()
        elif self.auto_area():
            self.translate_spot()  # alan henüz bulunmadı: yeri bu seferlik gösterilir
        else:
            self.select_area()

    def toggle_overlay(self):
        self.overlay.set_hidden(not self.overlay.hidden)
        for area in self.areas:
            area.overlay.set_hidden(self.overlay.hidden)

    def _clear_screen(self):
        """Tarama bekler, programın pencereleri çekilir. Eski hâline döndüren işlevi verir."""
        self._hold(True)
        for overlay in (self.overlay, *(a.overlay for a in self.areas)):
            overlay.clear()
        window_was_open = self.window.isVisible() and not self.window.isMinimized()
        if window_was_open:
            self.window.hide()  # altyazıyı örtmesin

        def restore():
            self._selector = None
            self._hold(False)
            self.window.pages['home'].update_state()
            if window_was_open:
                self.window.go(self.window.current)
                self.show_window()
        return restore

    def _set_region(self, region):
        first_region = not region_valid(SETTINGS)
        self.finder.stop()
        SETTINGS.update(region, otomatik_alan=False)  # elle seçilen yeri program değiştirmez
        if self._before is not None:
            self._before.update(region, otomatik_alan=False)
        cfg.save_settings()
        self.window.settings_changed({'otomatik_alan'}, None)
        self.pipeline.reset()
        if first_region and SETTINGS['baslangicta_baslat']:
            self.pipeline.set_paused(False)

    def select_area(self):
        if self._selector:
            return
        restore = self._clear_screen()

        def done(region):
            if region:
                self._set_region(region)
            restore()
        self._selector = AreaSelector(done)

    def add_area(self):
        """Ek alan seçtirir."""
        if self._selector:
            return
        restore = self._clear_screen()

        def done(region):
            restore()
            if region:
                self.change({'ek_alanlar': pack_regions([*extra_regions(), region])})
                self.flush()
        self._selector = AreaSelector(done)

    def find_area(self):
        """Alanı programın bulmasına bırakır ve çeviriyi başlatır."""
        self.change({'otomatik_alan': True})
        self.flush()
        self.pipeline.set_paused(False)

    def translate_spot(self):
        """Bir kerelik: seçilen yerdeki yazıyı okuyup çevirir. Asıl altyazı alanı değişmez."""
        if self._selector:
            return
        restore = self._clear_screen()

        def done(region):
            image = None
            if region:
                try:
                    image = capture.grab(region)  # pencereler geri gelmeden
                except Exception as e:
                    log.warning('Görüntü alınamadı: %s', type(e).__name__)
            restore()
            if image is not None:
                self._quick = card = QuickCard(region, screen_for(monitor_for(region, monitors())))
                card.destroyed.connect(lambda *_: setattr(self, '_quick', None) if self._quick is card else None)
                settings = dict(SETTINGS, isleme_modu='otomatik')
                Worker(self, lambda: self._read_spot(image, settings), lambda result: self._spot_ready(card, result))
        self._selector = AreaSelector(done, 'quick_hint')

    def _read_spot(self, image, s):
        try:
            text = self.reader.read(image, s).text
        finally:
            self.reader.retry_all_modes()  # asıl altyazının okuma yöntemi etkilenmesin
        if not text:
            return '', ''
        source = apply_rules(text, parse_rules(s['kaynak_duzeltmeleri']))
        if same_language(s['kaynak_dil'], s['hedef_dil']):
            return source, source
        return apply_rules(self.translator.translate(source, s).text, parse_rules(s['ceviri_duzeltmeleri'])), source

    def _spot_ready(self, card, result):
        if self._quick is not card:
            return  # bu arada kapatıldı
        if isinstance(result, TranslationError):
            card.show_result(get_lang('translation_error_' + result.kind))
        elif isinstance(result, OcrError):
            card.show_result(get_lang('ocr_error_' + result.kind))
        elif isinstance(result, Exception):
            log.error('Alan çevrilemedi: %s', type(result).__name__)
            card.show_result(get_lang('translation_error_servis'))
        else:
            text, source = result
            card.show_result(text or get_lang('ocr_reason_metin_yok'), source)
            if source:
                self.history.add(source, text, SETTINGS['ceviri_servis'], channel=-1)
                self.history.close_last(channel=-1)

    def finish_setup(self, values):
        self.window.setup = None
        self.change(values)
        self.flush()
        self.window.refresh()
        self.window.go('home')
        if not self.can_run():
            self.select_area()
        elif SETTINGS['baslangicta_baslat']:
            self.pipeline.set_paused(False)

    def quit(self):
        self.flush()
        if self.file_job:
            self.file_job.stop()
        self.listener.stop()
        self.finder.stop()
        for area in self.areas:
            area.pipeline.stop()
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
        if source and values.get('kaynak_dil') and SETTINGS['kaynak_dil'] == self._detected:
            self.pipeline.languages.rejected.add(self._detected)  # kullanıcı programın seçtiği dili geri çevirdi
        if self._before is None:
            self._before = dict(SETTINGS)
        SETTINGS.update(values)
        self.window.settings_changed(set(values), source)
        self._save.start(0 if 'tema' in values else SAVE_DELAY)  # görünüm beklemeden değişsin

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
        if changed & {'arayuz_dili', 'tema'}:
            self._rebuild('tema' in changed)
        if 'yakalama' in changed:
            capture.set_method(SETTINGS['yakalama'])
        if 'api_anahtari' in changed:
            self.quota, self._quota_time = None, -QUOTA_INTERVAL
        if changed & {'onbellek_boyutu', 'onbellek_diskte'}:
            self.translator.cache.configure(SETTINGS['onbellek_boyutu'], cache_path())
        if 'gecmis_boyutu' in changed:
            self.history.resize(SETTINGS['gecmis_boyutu'])
        if changed & set(cfg.HOTKEY_KEYS) and not ('hotkeys' in self.window.pages and self.window.pages['hotkeys'].busy):
            self.suspend_hotkeys(False)
        if changed & {'api_anahtari', 'ceviri_servis', 'otomatik_gecis', 'hedef_dil', 'kaynak_dil',
                      'sozluk'}:
            self.translator.reset()
        if changed & {'otomatik_alan', 'sesten_cevir', 'left', 'top', 'width', 'height'}:
            self.update_finder()
        if changed & {'sesten_cevir', 'konusma_modeli', 'kaynak_dil'}:
            self.update_listener()
        if 'sesli_oku' in changed and not SETTINGS['sesli_oku']:
            self.speaker.silence()
        if changed & {'ek_alanlar', 'konum_modu'}:
            self._areas_changed()
        if changed - LOOK_KEYS:
            self._errors.clear()
            for pipeline in (self.pipeline, *(a.pipeline for a in self.areas)):
                pipeline.reset()
        for overlay in (self.overlay, *(a.overlay for a in self.areas)):
            overlay.apply_settings()
        self.window.guard()
        self.refresh_tray()

    def _rebuild(self, theme):
        setup = self.window.setup is not None
        self.window.setUpdatesEnabled(False)
        self.window.clear()  # önce boşaltılır: stil, atılacak yüzlerce öğeye uygulanmaz
        if theme:
            apply_theme(self.qt, SETTINGS['tema'])
        self.window.build()
        if setup:
            self.window.show_setup()
        self.window.setUpdatesEnabled(True)

    def _system_theme(self, _scheme):
        if SETTINGS['tema'] == 'sistem':
            self._rebuild(True)

    def _screens_changed(self):
        self.overlay.apply_settings()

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
