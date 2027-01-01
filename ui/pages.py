"""Ayar sayfaları."""
import logging
import os
import threading

import cv2
import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFontDatabase, QImage, QLinearGradient, QPainter, QPainterPath, QPixmap, QPolygonF
from PySide6.QtWidgets import QAbstractButton, QApplication, QFileDialog, QHBoxLayout, QLineEdit, QMenu, QSizePolicy, QWidget

import config_manager as cfg
from config_manager import SETTINGS, get_lang
from core import gallery, imaging, rapid
from core.languages import SOURCE_LANGUAGES, download_language, installed_languages
from core.ocr import OcrError
from core.translate import DeepLService, GoogleService, TranslationError
from core.winapi import autostart_enabled, open_programs, set_autostart
from .form import SERVICE_NAMES, Page, TextField, label_text
from .overlay import Artwork, main_monitor, monitor_for, monitors
from .theme import C, font
from .widgets import (Card, Confirm, KeyField, RangeSlider, Row, Segments, Switch, box, button, label, row_layout)

log = logging.getLogger('sfe.arayuz')
GALLERY_ROWS = 30


class Worker(QObject):
    """Uzun işi arka planda yapar, sonucu (ya da hatayı) arayüz iş parçacığında bildirir."""
    finished = Signal(object)

    def __init__(self, parent, work, done):
        super().__init__(parent)
        self.finished.connect(done)

        def run():
            try:
                result = work()
            except Exception as e:  # sonuç kullanıcıya gösterilir
                result = e
            try:
                self.finished.emit(result)
            except RuntimeError:
                pass  # sayfa bu arada kapandı
        threading.Thread(target=run, daemon=True).start()


def source_options(missing_mark=True):
    installed = installed_languages(SETTINGS['tesseract_yolu'], cfg.DATA_DIR)
    missing = get_lang('settings_language_missing')
    return {name if code in installed or not missing_mark else f'{name}  ·  {missing}': code
            for code, (name, _, _) in SOURCE_LANGUAGES.items()}


def popup_menu(parent):
    menu = QMenu(parent)
    menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    return menu


def to_pixmap(image):
    """BGRA ya da tek kanallı numpy görüntüsü -> QPixmap."""
    image = np.ascontiguousarray(image)
    h, w = image.shape[:2]
    if image.ndim == 2:
        return QPixmap.fromImage(QImage(image.data, w, h, w, QImage.Format.Format_Grayscale8))
    return QPixmap.fromImage(QImage(image.data, w, h, 4 * w, QImage.Format.Format_RGB32))


class Stage(QWidget):
    """Ekrandan alınan görüntüyü vizör köşeleriyle gösterir."""
    picked = Signal(int, int)

    def __init__(self, height, pickable=False):
        super().__init__()
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.image, self.note = None, ''
        self._area = QRectF()
        self.pickable = pickable
        if pickable:
            self.setCursor(Qt.CursorShape.CrossCursor)

    def show_image(self, image, note=''):
        self.image, self.note = image, note
        self.update()

    def mousePressEvent(self, event):
        at = event.position()
        if self.pickable and self.image and self._area.contains(at):
            self.picked.emit(int((at.x() - self._area.x()) / self._area.width() * self.image.width()),
                             int((at.y() - self._area.y()) / self._area.height() * self.image.height()))

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()), 11, 11)
        p.setClipPath(clip)
        p.fillRect(self.rect(), QColor(C.well))
        if self.image:
            room = QSize(self.width() - 40, self.height() - 32)
            size = self.image.size()
            if size.width() > room.width() or size.height() > room.height():
                size.scale(room, Qt.AspectRatioMode.KeepAspectRatio)
            self._area = QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2, size.width(), size.height())
            p.drawPixmap(self._area, self.image, QRectF(self.image.rect()))
        elif self.note:
            p.setPen(QColor('#A0A8B0'))
            p.setFont(font(13))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.note)


# --- Çeviri ---

class ServiceRow(QAbstractButton):
    """Seçilebilir hizmet satırı."""

    def __init__(self, name, description):
        super().__init__()
        self.name, self.description = name, description
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(60)
        self.setAccessibleName(name)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(300, 60)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle, on = self.height() / 2, self.isChecked()
        if self.underMouse() and not on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(C.raised))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(4, 1, -4, -1), 8, 8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C.accent_hover if on and self.hasFocus() else C.accent if on else C.faint if self.hasFocus() else C.line2))
        p.drawEllipse(QPointF(28, middle), 9, 9)
        if on:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(C.accent_ink))
            p.drawEllipse(QPointF(28, middle), 3.5, 3.5)
        p.setPen(QColor(C.text))
        p.setFont(font(14, 600))
        p.drawText(QRectF(52, middle - 21, self.width() - 64, 21), Qt.AlignmentFlag.AlignVCenter, self.name)
        p.setPen(QColor(C.muted))
        p.setFont(font(12))
        text = p.fontMetrics().elidedText(self.description, Qt.TextElideMode.ElideRight, self.width() - 66)
        p.drawText(QRectF(52, middle, self.width() - 64, 20), Qt.AlignmentFlag.AlignVCenter, text)

    def enterEvent(self, _event):
        self.update()

    def leaveEvent(self, _event):
        self.update()


class TranslationPage(Page):
    title = 'settings_tab_translation'

    def build(self):
        self.section('group_languages')
        self.download_button = button(get_lang('settings_download_language'), self.download, name='import')
        self.source_row = self.select('kaynak_dil', source_options(), 'desc_source', extra=self.download_button)
        self.switch('otomatik_dil', 'desc_auto_language')
        self.select('hedef_dil', cfg.SUPPORTED_TARGET_LANGUAGES)

        card = self.section('group_service')
        self.services = {}
        for name, hint in (('deepl', 'svc_deepl_desc'), ('google', 'svc_google_desc')):
            row = self.services[name] = card.add(ServiceRow(SERVICE_NAMES[name], get_lang(hint)))
            row.clicked.connect(lambda _=False, n=name: (self.app.change({'ceviri_servis': n}), self._show_service()))
        self.fields['ceviri_servis'] = lambda _v: self._show_service()

        key = TextField(SETTINGS['api_anahtari'], 280, password=True)
        eye = button('', lambda: self._toggle_key(key), 'ghost', 'reading')
        eye.setToolTip(get_lang('settings_show_key'))
        self.key = key
        deepl_row = self.field('api_anahtari', key, extra=eye)
        shared = [self.number('baglam_satir_sayisi', zero=True, hint='desc_context'), self.segments('deepl_uslup')]
        self.rows = {'deepl': [deepl_row, *shared, self.switch('anahtari_koru', 'desc_protect_key')], 'google': []}
        self.test_row = Row('', button(get_lang('settings_test_service'), self.test))
        self.test_row.title.setText(get_lang('service_check'))
        card.add(self.test_row)
        self.switch('otomatik_gecis', 'desc_auto_switch')

        self.section('group_cache')
        self.number('onbellek_boyutu', 100, zero=True, hint='desc_cache')
        self.switch('onbellek_diskte', 'desc_cache_disk')
        self.action(get_lang('settings_clear_cache'), get_lang('history_clear'), self._clear_cache, name='trash')
        self._show_service()
        self._source_changed()

    def _show_service(self):
        current = SETTINGS['ceviri_servis']
        self.services[current].setChecked(True)
        for row in {row for rows in self.rows.values() for row in rows}:
            row.set_shown(row in self.rows[current])
        self._status('')

    def _status(self, text, tone='muted'):
        hint = self.test_row.hint
        hint.setText(text)
        hint.setProperty('tone', tone)
        hint.style().polish(hint)
        hint.setVisible(bool(text))

    def _toggle_key(self, field):
        hidden = field.echoMode() == QLineEdit.EchoMode.Password
        field.setEchoMode(QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password)

    def refresh(self):
        super().refresh()
        self._source_changed()

    def changed(self, keys):
        if 'kaynak_dil' in keys:
            self._source_changed()

    def _source_changed(self):
        self.download_button.setVisible(
            SETTINGS['kaynak_dil'] not in installed_languages(SETTINGS['tesseract_yolu'], cfg.DATA_DIR))

    def test(self):
        """DeepL için yalnızca kullanım bilgisi sorulur, kota harcanmaz."""
        name, key = SETTINGS['ceviri_servis'], self.key.text().strip()
        self._status(get_lang('service_testing'))

        def work():
            service = DeepLService(key) if name == 'deepl' else GoogleService()
            try:
                if name == 'deepl':
                    used, limit = service.usage()
                    return get_lang('service_ok_usage', used=f'{used:,}', limit=f'{limit or 0:,}')
                return get_lang('service_ok', text=service.translate('Hello.', 'eng', SETTINGS['hedef_dil']))
            finally:
                service.close()

        def done(result):
            if isinstance(result, Exception):
                self._status(get_lang('translation_error_' + (result.kind if isinstance(result, TranslationError) else 'servis')),
                             'danger')
            else:
                self._status(result, 'accent')
        Worker(self, work, done)

    def download(self):
        lang = SETTINGS['kaynak_dil']
        name = SOURCE_LANGUAGES[lang][0]
        self.download_button.setEnabled(False)
        self.source_row.hint.setText(get_lang('download_running', name=name))

        def done(result):
            self.download_button.setEnabled(True)
            self.source_row.hint.setText(get_lang('desc_source'))
            if isinstance(result, Exception):
                self.app.toast(get_lang('download_failed', error=type(result).__name__))
                return
            self.app.toast(get_lang('download_done', name=name))
            self.reload_sources()
            self.app.pipeline.reset()
        Worker(self, lambda: download_language(lang, cfg.DATA_DIR), done)

    def reload_sources(self):
        select = self.fields['kaynak_dil'].__self__
        select.set_options(source_options(), SETTINGS['kaynak_dil'])
        self._source_changed()

    def shown(self):
        self.reload_sources()

    def _clear_cache(self):
        self.app.translator.cache.clear()
        self.app.toast(get_lang('cache_cleared'))


# --- Okuma ---

def range_from_pixel(patch):
    """Tıklanan noktanın çevresindeki renkten HSV aralığı üretir."""
    hsv = cv2.cvtColor(cv2.cvtColor(patch, cv2.COLOR_BGRA2BGR), cv2.COLOR_BGR2HSV).reshape(-1, 3)
    h, s, v = (int(x) for x in np.median(hsv, axis=0))
    if s < 40:  # beyaz/gri: renk tonu anlamsızdır, parlaklık belirler
        low, high = (0, 0, max(0, v - 50)), (180, min(255, s + 30), 255)
    else:
        low, high = ((h - 12) % 180, max(0, s - 70), max(0, v - 70)), ((h + 12) % 180, 255, 255)
    return {f'renk_{b}_sinir_{c}': value for b, values in (('alt', low), ('ust', high)) for c, value in zip('hsv', values)}


class ReadingPage(Page):
    title = 'nav_reading'
    preview_ready = Signal(object, object)

    def build(self):
        self._image = self._signature = None
        self._busy = False
        self._timer = QTimer(self, interval=250)
        self._timer.timeout.connect(self._tick)
        self.preview_ready.connect(self._show_preview)

        self.stage = Stage(118, pickable=True)
        self.stage.picked.connect(self._pick)
        self.processed = Stage(92)
        self.read_text = label('', px=16, weight=600, wrap=True)
        self.read_info = label('', 'muted', 12)
        texts = row_layout(self.read_text, self.read_info, vertical=True, spacing=2)
        self.area_button = button(get_lang('home_change_area'), self.app.select_area, name='area')
        card = Card()
        body = QWidget()
        body.setLayout(row_layout(
            row_layout(label(get_lang('preview_original'), 'muted', 12), None, label(get_lang('preview_pick_hint'), 'faint', 12)),
            self.stage, label(get_lang('preview_processed'), 'muted', 12), self.processed,
            vertical=True, spacing=8, margins=(14, 12, 14, 12)))
        foot = QHBoxLayout()
        foot.setContentsMargins(2, 4, 0, 0)
        foot.addLayout(texts, 1)
        foot.addWidget(self.area_button, 0, Qt.AlignmentFlag.AlignVCenter)
        body.layout().addLayout(foot)
        card.add(body)
        self.column.addWidget(card)

        self.section('group_area')
        self.switch('otomatik_alan', 'desc_auto_area').set_shown(rapid.installed())

        self.section('group_image')
        self.select('isleme_modu', width=290)
        self.ranges = {}
        self.color_row = self.card.add(Row(get_lang('color_text'), self._ranges(), get_lang('desc_color'), below=True))
        self.threshold_row = self.slider('esik_degeri')
        self.invert_row = self.switch('otomatik_ters_cevirme', 'desc_invert')
        self.invert_level_row = self.slider('otomatik_ters_cevirme_esigi')
        self.segments('ocr_buyutme', {get_lang('opt_scale_otomatik'): 'otomatik', '1×': '1', '2×': '2', '3×': '3'}, 'desc_scale')

        self.section('group_areas')
        self.fields['ek_alanlar'] = lambda _v: self._list_areas()
        self._list_areas()

        self.section('group_scan')
        self.number('kontrol_araligi', 0.05, get_lang('unit_s'), hint='desc_interval')
        self.number('yazim_bekleme', 0.1, get_lang('unit_s'), zero=True, hint='desc_typing')
        self.switch('akilli_benzerlik', 'desc_smart')
        self.slider('kaynak_metin_benzerlik_esigi', 0.01, '%', hint='desc_similarity')
        self.number('kaynak_metin_min_uzunluk', hint='desc_min_length')

        self.section('group_advanced')
        self.slider('ocr_guven_esigi', unit='%', hint='desc_confidence')
        self.switch('degismeyen_kareyi_atla', 'desc_skip')
        self.select('ocr_motoru', hint='desc_engine', width=290)
        self.segments('yakalama', hint='desc_capture')
        self._mode_changed()

    def _list_areas(self):
        card = self._areas_card = getattr(self, '_areas_card', self.card)
        while card.column.count():
            card.column.takeAt(0).widget().deleteLater()
        regions = cfg.extra_regions()

        def remove(i):
            self.app.change({'ek_alanlar': cfg.pack_regions(regions[:i] + regions[i + 1:])})
            self._list_areas()
        for i, r in enumerate(regions):
            drop = button('', lambda i=i: remove(i), 'ghost', 'trash')
            drop.setToolTip(get_lang('profiles_delete'))
            card.add(Row(get_lang('area_name', n=i + 2), drop, f"{r['width']} × {r['height']}"))
        add = button(get_lang('area_add'), self.app.add_area, name='plus')
        add.setEnabled(len(regions) < cfg.MAX_EXTRA)
        card.add(Row(get_lang('settings_extra_areas'), add, get_lang('desc_extra_areas')))

    def _ranges(self):
        grid = row_layout(vertical=True, spacing=6)
        rainbow = [QColor.fromHsv(min(359, i * 30), 255, 235).name() for i in range(13)]
        for channel, title, top, colors in (('h', 'color_hue', 180, rainbow), ('s', 'color_saturation', 255, None),
                                            ('v', 'color_brightness', 255, ['#000000', '#FFFFFF'])):
            low, high = f'renk_alt_sinir_{channel}', f'renk_ust_sinir_{channel}'
            control = RangeSlider(SETTINGS[low], SETTINGS[high], top, colors or ['#FFFFFF', '#FFFFFF'], wraps=channel == 'h')
            control.setAccessibleName(get_lang(title))
            name, value = label(get_lang(title), 'muted', 13), label('', 'muted', 12)
            name.setFixedWidth(100)
            value.setFixedWidth(68)
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            line = row_layout(name, spacing=10)
            line.addWidget(control, 1)
            line.addWidget(value)
            grid.addLayout(line)
            self.ranges[channel] = (control, value)
            control.changed.connect(lambda a, b, l=low, h=high: (self.app.change({l: a, h: b}), self._show_ranges()))
            self.fields[low] = self.fields[high] = lambda _v: self._show_ranges()
        self._show_ranges()
        result = QWidget()
        result.setLayout(grid)
        return result

    def _show_ranges(self):
        if len(self.ranges) < 3:
            return
        for channel, (control, value) in self.ranges.items():
            low, high = SETTINGS[f'renk_alt_sinir_{channel}'], SETTINGS[f'renk_ust_sinir_{channel}']
            control.set(low, high)
            value.setText(f'{low} – {high}')
        low, high = SETTINGS['renk_alt_sinir_h'], SETTINGS['renk_ust_sinir_h']
        middle = (low + high) // 2 if low <= high else ((low + high + 180) // 2) % 180
        self.ranges['s'][0].set_colors(['#FFFFFF', QColor.fromHsv(min(359, middle * 2), 255, 235).name()])

    def _mode_changed(self):
        mode = SETTINGS['isleme_modu']
        self.color_row.set_shown(mode in ('renk_filtresi', 'otomatik'))
        self.threshold_row.set_shown(mode == 'gri_esik')
        self.invert_row.set_shown(mode in ('gri_esik', 'adaptif_esik'))
        self.invert_level_row.set_shown(mode in ('gri_esik', 'adaptif_esik'))

    def changed(self, keys):
        self._signature = None
        if 'isleme_modu' in keys:
            self._mode_changed()

    def refresh(self):
        super().refresh()
        self.changed({'isleme_modu'})

    # --- Canlı önizleme: yakalama ve OCR arka planda, çizim burada ---

    def shown(self):
        self._signature = None
        self._timer.start()
        self._tick()

    def left(self):
        self._timer.stop()

    def _tick(self):
        if not imaging.region_valid(SETTINGS):
            self.stage.show_image(None, get_lang('home_auto_area' if self.app.auto_area() else 'home_no_region'))
            self.processed.show_image(None)
            self.read_text.setText('' if self.app.auto_area() else get_lang('ocr_error_bolge'))
            self.read_info.setText('')
            return
        if self._busy:
            return
        self._busy = True
        settings, signature = dict(SETTINGS), self._signature

        def work():
            result = image = None
            try:
                image = imaging.grab(imaging.region_of(settings))
                current = self.app.reader.signature(image, settings)
                if not imaging.looks_unchanged(signature, current):
                    self._signature = current
                    result = self.app.reader.read(image, settings)
            except OcrError as e:
                result = e
            except Exception:  # ekran kilitliyken yakalama başarısız olur; sonraki denemede düzelir
                pass
            try:
                self.preview_ready.emit(image, result)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _show_preview(self, image, result):
        self._busy = False
        if image is None:
            return
        self._image = image
        self.stage.show_image(to_pixmap(image))
        if isinstance(result, OcrError):
            self.read_text.setText(get_lang('ocr_error_' + result.kind))
            self.read_info.setText('')
        elif result:
            self.processed.show_image(to_pixmap(result.binary))
            self.read_text.setText(result.text or get_lang('ocr_reason_' + result.reason))
            self.read_info.setText(get_lang('preview_info', confidence=round(result.confidence), ms=round(result.ms),
                                            mode=get_lang('opt_mode_' + result.mode)))

    def _pick(self, x, y):
        if self._image is None:
            return
        patch = self._image[max(0, y - 1):y + 2, max(0, x - 1):x + 2]
        if patch.size:
            self.app.change({'isleme_modu': 'renk_filtresi', **range_from_pixel(patch)})
            self.refresh()


# --- Görünüm ---

class Scene(QWidget):
    """Katmanın, gerçek çizim koduyla örnek bir sahne üzerindeki görünümü."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(216)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h, s = self.width(), self.height(), SETTINGS
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()), 12, 12)
        p.setClipPath(clip)
        sky = QLinearGradient(0, 0, 0, h)
        for at, color in ((0, '#31445A'), (0.55, '#7E7F86'), (1, '#C79A78')):
            sky.setColorAt(at, QColor(color))
        p.fillRect(self.rect(), sky)
        p.setPen(Qt.PenStyle.NoPen)
        for color, points in (('#4B5666', ((0, .66), (.16, .44), (.3, .6), (.47, .36), (.66, .62), (.82, .46), (1, .64))),
                              ('#2A323C', ((0, .82), (.2, .7), (.42, .84), (.63, .68), (.86, .82), (1, .74)))):
            p.setBrush(QColor(color))
            p.drawPolygon(QPolygonF([QPointF(x * w, y * h) for x, y in points] + [QPointF(w, h), QPointF(0, h)]))
        subtitle = QRectF(w / 2 - 190, h - 50, 380, 34)
        p.setFont(font(19, 600))
        p.setPen(QColor(0, 0, 0, 170))
        p.drawText(subtitle.translated(1, 1.5), Qt.AlignmentFlag.AlignCenter, SAMPLE)
        p.setPen(QColor('#FFFFFF'))
        p.drawText(subtitle, Qt.AlignmentFlag.AlignCenter, SAMPLE)
        mode = s['konum_modu']
        name = get_lang('preview_name')
        sample = {'text': get_lang('preview_sample'), 'source': SAMPLE}
        if s['konusani_ayir']:
            sample.update(text=f"{name}: {sample['text']}", names=[name])
        art = Artwork([sample], s, (w - 60) * s['azami_genislik'] / 100,
                      (subtitle.width(), subtitle.height()) if mode == 'bolge_uzeri' else None)
        y = {'serbest': min(26 + min(60, max(0, s['ekran_ust_bosluk'] / 14)), subtitle.top() - art.height - 6), 'bolge_ustu': subtitle.top() - art.height - 8,
             'bolge_alti': h - art.height - 6, 'bolge_uzeri': subtitle.center().y() - art.height / 2}[mode]
        art.draw(p, (w - art.width) / 2, min(max(4, y), h - art.height - 4), solid=mode == 'bolge_uzeri')


SAMPLE = 'I never said it would be easy.'


class AppearancePage(Page):
    title = 'nav_appearance'

    def build(self):
        self.scene = Scene()
        self.pinned.addWidget(self.scene)
        self.section('group_text')
        self.select('font_ailesi', {n: n for n in [*QFontDatabase.families(), SETTINGS['font_ailesi']] if not n.startswith('@')})
        self.number('font_boyutu', unit='pt')
        styles = {}
        for key in ('font_kalin', 'font_italik', 'font_alti_cizili'):
            b = styles[key] = button(label_text(key))
            b.setCheckable(True)
            b.setChecked(SETTINGS[key])
            b.clicked.connect(lambda on, k=key: self.app.change({k: on}))
            self.fields[key] = b.setChecked
        holder = QWidget(objectName='segments')
        holder.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        holder.setLayout(row_layout(*styles.values(), spacing=2, margins=(3, 3, 3, 3)))
        self.card.add(Row(get_lang('font_style'), holder))
        self.color('font_rengi')
        self.slider('kontur_kalinligi', unit=' px')
        self.outline_row = self.color('kontur_rengi')

        self.section('group_speaker')
        self.switch('konusani_ayir', 'desc_speakers')
        self.name_row = self.color('isim_rengi')

        self.section('group_box')
        self.switch('arka_plan_goster')
        self.box_rows = [self.color('arka_plan_rengi'), self.slider('seffaflik', 0.01, '%', step=5),
                         self.slider('kose_yuvarlama', unit=' px')]

        self.section('settings_position')
        self.select('konum_modu', width=300, hint='desc_cover')
        self.margin_row = self.number('ekran_ust_bosluk', 5, 'px', hint='desc_top_margin')
        self.slider('azami_genislik', unit='%', step=5, hint='desc_max_width')
        self.lines_row = self.number('azami_satir')

        self.section('group_behavior')
        self.number('ceviri_omru', 0.5, get_lang('unit_s'))
        self.switch('kaynak_ekrandayken_goster', 'desc_keep')
        self.switch('kaynagi_goster')
        self.switch('tiklama_gecirgen', 'desc_click_through')

        self.changed(())

    def changed(self, _keys):
        self.scene.update()
        s = SETTINGS
        self.outline_row.set_shown(s['kontur_kalinligi'] > 0)
        self.name_row.set_shown(s['konusani_ayir'])
        for row in self.box_rows:
            row.set_shown(s['arka_plan_goster'])
        self.margin_row.set_shown(s['konum_modu'] == 'serbest')
        self.lines_row.set_shown(s['konum_modu'] != 'bolge_uzeri')

    def refresh(self):
        super().refresh()
        self.changed(())


# --- Kısayollar ---

class HotkeysPage(Page):
    title = 'settings_tab_hotkeys'

    def build(self):
        self.busy = False   # tuş bekleniyor; kısayollar kapalı
        self._resume = QTimer(self, singleShot=True, interval=300)
        self._resume.timeout.connect(self._resumed)
        self.column.addWidget(label(get_lang('settings_hotkey_info'), 'muted', 13, wrap=True))
        self.card = Card()
        self.column.addWidget(self.card)
        for key in cfg.HOTKEY_KEYS:
            field = KeyField(SETTINGS[key])
            field.setAccessibleName(label_text(key))
            self.fields[key] = field.set
            field.changed.connect(lambda value, k=key, f=field: self._assign(k, value, f))
            field.listening.connect(self._listening)
            self.card.add(Row(label_text(key), field))

    def _assign(self, key, value, field):
        if value and any(SETTINGS[k] == value for k in cfg.HOTKEY_KEYS if k != key):
            field.set(SETTINGS[key])
            self.app.toast(get_lang('error_body_hotkey_conflict'))
        else:
            self.app.change({key: value})

    def _listening(self, on):
        """F10 atanırken program kapanmasın. Tuş bırakıldıktan biraz sonra açılır; yoksa atanan tuş hemen çalışır."""
        self.busy = True
        if on:
            self._resume.stop()  # önceki alanın bekleyen açılışı bu alanı bozmasın
            self.app.suspend_hotkeys(True)
        else:
            self._resume.start()

    def _resumed(self):
        self.busy = False
        self.app.suspend_hotkeys(False)

    def left(self):
        if self._resume.isActive():
            self._resume.stop()
            self._resumed()


# --- Düzeltmeler ---

class CorrectionsPage(Page):
    title = 'settings_tab_corrections'

    def build(self):
        self.key = 'kaynak_duzeltmeleri'
        choices = {label_text(k): k for k in ('kaynak_duzeltmeleri', 'sozluk', 'ceviri_duzeltmeleri')}
        self.which = Segments(choices, self.key)
        self.which.changed.connect(self._switch)
        self.column.addWidget(self.which, 0, Qt.AlignmentFlag.AlignLeft)
        self.hint = label('', 'muted', 13, wrap=True)
        self.column.addWidget(self.hint)
        self.holder = row_layout(vertical=True)
        self.column.addLayout(self.holder)
        self.column.addWidget(box(button(get_lang('corr_add'), lambda: self._add('', '', True), name='plus'), None,
                                  button(get_lang('settings_button_import'), self._import, 'ghost', 'import'),
                                  button(get_lang('settings_button_export'), self._export, 'ghost', 'export')))
        self.fields = {k: lambda _v: None for k in choices.values()}
        self._load()

    def _switch(self, key):
        self.key = key
        self._load()

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, label_text(self.key), self.key + '.txt', 'TXT (*.txt)')
        if path:
            try:
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(SETTINGS[self.key] + '\n')
            except OSError as e:
                self.app.toast(str(e))

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, label_text(self.key), '', 'TXT (*.txt)')
        if path:
            self.import_rules(path)

    def import_rules(self, path):
        """Dosyadaki kurallar eklenir; aynı metin için var olan kural korunur."""
        try:
            with open(path, encoding='utf-8-sig') as f:
                lines = [line.strip() for line in f.read(1_000_000).splitlines()]
        except (OSError, UnicodeDecodeError) as e:
            self.app.toast(str(e))
            return
        have = {line.split('=>')[0].strip() for line in SETTINGS[self.key].splitlines()}
        new = [x for x in lines if '=>' in x and x[0] != '#' and x.split('=>')[0].strip() not in have | {''}]
        if new:
            self.app.change({self.key: '\n'.join([*SETTINGS[self.key].splitlines(), *new])})
            self._load()
        self.app.toast(get_lang('rules_imported', count=len(new)))

    def _load(self):
        self.hint.setText(get_lang('terms_hint' if self.key == 'sozluk' else 'corrections_hint'))
        while self.holder.count():
            self.holder.takeAt(0).widget().deleteLater()
        self.rules, self.comments = [], []
        self.card = Card()
        self.empty = label(get_lang('corr_empty'), 'faint', 13)
        self.empty.setContentsMargins(18, 18, 18, 18)
        self.card.column.addWidget(self.empty)
        self.holder.addWidget(self.card)
        for line in SETTINGS[self.key].splitlines():
            if '=>' in line and not line.lstrip().startswith('#'):
                old, new = (part.strip() for part in line.split('=>', 1))
                self._add(old, new)
            elif line.strip():
                self.comments.append(line)

    def _add(self, old, new, focus=False):
        first = QLineEdit(old, placeholderText=get_lang('corr_from'))
        second = QLineEdit(new, placeholderText=get_lang('corr_to'))
        arrow = label('→', 'faint', 16)
        row = QWidget()
        remove = button('', lambda: self._remove(row, pair), 'ghost', 'trash')
        remove.setToolTip(get_lang('profiles_delete'))
        layout = row_layout(margins=(14, 9, 10, 9), spacing=10)
        layout.addWidget(first, 1)
        layout.addWidget(arrow)
        layout.addWidget(second, 1)
        layout.addWidget(remove)
        row.setLayout(layout)
        pair = (first, second)
        self.rules.append(pair)
        self.empty.hide()
        self.card.column.addWidget(row)
        for field in pair:
            field.editingFinished.connect(self._save)
        if focus:
            first.setFocus()

    def _remove(self, row, pair):
        self.rules.remove(pair)
        row.deleteLater()
        self.empty.setVisible(not self.rules)
        self._save()

    def _save(self):
        lines = self.comments + [f'{a.text().strip()} => {b.text().strip()}' for a, b in self.rules if a.text().strip()]
        text = '\n'.join(lines)
        if text != SETTINGS[self.key]:
            self.app.change({self.key: text})

    def refresh(self):
        self._load()


# --- Profiller ---

class ProfilesPage(Page):
    title = 'settings_tab_profiles'

    def build(self):
        self.column.addWidget(label(get_lang('profiles_hint'), 'muted', 13, wrap=True))
        self.name = QLineEdit(placeholderText=get_lang('profile_new'))
        self.name.setMaxLength(60)
        self.name.returnPressed.connect(self._create)
        line = row_layout(margins=(0, 6, 0, 6))
        line.addWidget(self.name, 1)
        line.addWidget(button(get_lang('profiles_save'), self._create, 'primary'))
        self.column.addLayout(line)
        self.holder = row_layout(vertical=True)
        self.column.addLayout(self.holder)
        self.section('group_behavior')
        self.switch('otomatik_profil', 'desc_auto_profile')
        self._list()

        self.section('group_gallery')
        self.gallery_button = button(get_lang('gallery_get'), self.load_gallery, name='import')
        self.card.add(Row(get_lang('gallery_title'), self.gallery_button, get_lang('gallery_hint')))
        self.gallery_search = QLineEdit(placeholderText=get_lang('gallery_search'), clearButtonEnabled=True)
        self.gallery_search.textChanged.connect(lambda _t: self._show_gallery())
        self.column.addWidget(self.gallery_search)
        self.gallery_holder = row_layout(vertical=True)
        self.column.addLayout(self.gallery_holder)
        self.titles = None
        self._show_gallery()

    # --- Hazır oyun profilleri ---

    def load_gallery(self):
        self.gallery_button.setEnabled(False)

        def done(result):
            self.gallery_button.setEnabled(True)
            if isinstance(result, Exception):
                self.app.toast(get_lang('gallery_failed'))
            else:
                self.titles = result
                self._show_gallery()
        Worker(self, gallery.titles, done)

    def _show_gallery(self):
        while self.gallery_holder.count():
            self.gallery_holder.takeAt(0).widget().deleteLater()
        self.gallery_search.setVisible(bool(self.titles))
        if self.titles is None:
            return
        query = self.gallery_search.text().casefold()
        found = [t for t in self.titles if query in t.casefold()]
        card = Card()
        for title in found[:GALLERY_ROWS]:
            card.add(Row(title, button(get_lang('gallery_add'), lambda t=title: self._add_shared(t), name='plus')))
        if not found or len(found) > GALLERY_ROWS:
            text = get_lang('gallery_more', count=len(found) - GALLERY_ROWS) if found else get_lang('history_no_match' if self.titles else 'gallery_empty')
            note = label(text, 'faint', 13)
            note.setContentsMargins(18, 18, 18, 18)
            card.column.addWidget(note)
        self.gallery_holder.addWidget(card)

    def _add_shared(self, title):
        def done(result):
            if isinstance(result, Exception):
                self.app.toast(get_lang('gallery_failed'))
            elif title in cfg.list_profiles():
                Confirm(self.window(), get_lang('gallery_overwrite', name=title), '', get_lang('profiles_update'),
                        lambda: self.install_shared(title, result), danger=False)
            else:
                self.install_shared(title, result)
        Worker(self, lambda: gallery.fetch(title), done)

    def install_shared(self, title, data):
        """İndirilen profili bu ekrana uyarlayıp profillerin arasına koyar; kullanıcı "Yükle" diyene ya da oyunu açana kadar etkin olmaz."""
        try:
            values, game = gallery.convert(data, main_monitor(), SETTINGS['hedef_dil'])
            if game and cfg.profile_games().get(game, title) != title:
                game = ''  # bu oyuna kullanıcının kendi profili bağlı
            cfg.store_profile(title, values, game)
        except (OSError, ValueError, AttributeError) as e:
            log.warning('Profil eklenemedi: %s', type(e).__name__)
            self.app.toast(get_lang('gallery_invalid'))
            return
        self._list()
        self.app.toast(get_lang('gallery_added', name=title))

    def _share(self, name):
        """Dosyanın içeriği gösterilir; kullanıcı onaylarsa GitHub sayfası açılır. Göndermeyi kullanıcı orada kendisi yapar."""
        values = cfg.read_profile(name)
        region = {k: values.get(k, 0) for k in ('left', 'top', 'width', 'height')}
        text = gallery.dump(gallery.build(values, cfg.profile_game(name), monitor_for(region, monitors())))
        if not gallery.valid_title(name):
            self.app.toast(get_lang('gallery_bad_name'))
            return

        def accept():
            url, complete = gallery.share_url(name, text)
            if not complete:
                QApplication.clipboard().setText(text)
                self.app.toast(get_lang('gallery_pasted'))
            QDesktopServices.openUrl(QUrl(url))
        Confirm(self.window(), get_lang('gallery_share_title', name=name), get_lang('gallery_share_desc'), get_lang('gallery_share_open'),
                accept, danger=False, content=text)

    def _list(self):
        while self.holder.count():
            self.holder.takeAt(0).widget().deleteLater()
        card = Card()
        names = cfg.list_profiles()
        for name in names:
            game = cfg.profile_game(name)
            link = button(get_lang('profile_link'), kind='ghost')
            share = button('', lambda n=name: self._share(n), 'ghost', 'share')
            share.setToolTip(get_lang('gallery_share'))
            link.clicked.connect(lambda _=False, n=name, b=link: self._link(n, b))
            card.add(Row(name, box(link, button(get_lang('profiles_load'), lambda n=name: self.app.load_profile(n)),
                                   button(get_lang('profiles_update'), lambda n=name: self._save(n), 'ghost'),
                                   share, button('', lambda n=name: self._delete(n), 'ghost', 'trash')),
                         get_lang('profile_linked', game=game) if game else ''))
        if not names:
            empty = label(get_lang('profiles_empty'), 'faint', 13)
            empty.setContentsMargins(18, 18, 18, 18)
            card.column.addWidget(empty)
        self.holder.addWidget(card)

    def _link(self, name, anchor):
        """Açık programlar listelenir; seçilen program öne gelince profil kendiliğinden yüklenir."""
        programs, current = open_programs(), cfg.profile_game(name)
        menu = popup_menu(self)
        for exe, title in sorted(programs.items(), key=lambda x: x[1].casefold()):
            action = menu.addAction(f'{title[:48]}   ({exe})', lambda e=exe: self._linked(name, e))
            action.setCheckable(True)
            action.setChecked(exe == current)
        if not programs:
            menu.addAction(get_lang('profile_no_programs')).setEnabled(False)
        if current:
            menu.addSeparator()
            menu.addAction(get_lang('profile_unlink'), lambda: self._linked(name, ''))
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def _linked(self, name, game):
        cfg.link_profile(name, game)
        self._list()

    def _create(self):
        name = self.name.text().strip()
        if not name:
            self.name.setFocus()
        elif name in cfg.list_profiles():
            Confirm(self.window(), get_lang('profiles_overwrite', name=name), '', get_lang('profiles_update'),
                    lambda: self._save(name), danger=False)
        else:
            self._save(name)

    def _save(self, name):
        self.app.flush()
        try:
            name = cfg.save_profile(name)
        except (OSError, ValueError) as e:
            self.app.toast(str(e))
            return
        self.name.clear()
        self._list()
        self.app.refresh_tray()
        self.app.toast(get_lang('profiles_saved', name=name))

    def _delete(self, name):
        def accept():
            cfg.delete_profile(name)
            self._list()
            self.app.refresh_tray()
        Confirm(self.window(), get_lang('profiles_delete_confirm', name=name), '', get_lang('profiles_delete'), accept)

    def shown(self):
        self._list()


# --- Genel ---

class GeneralPage(Page):
    title = 'settings_tab_general'

    def build(self):
        self.section('group_app')
        self.select('arayuz_dili', {name: code for code, name in cfg.SUPPORTED_INTERFACE_LANGUAGES.items()})
        self.segments('tema')
        self.switch('baslangicta_baslat')
        self.switch('tepside_baslat', 'desc_start_in_tray')
        self.autostart = Switch(autostart_enabled())
        self.autostart.setAccessibleName(get_lang('settings_autostart'))
        self.autostart.clicked.connect(self._autostart)
        self.card.add(Row(get_lang('settings_autostart'), self.autostart, get_lang('desc_autostart')))
        self.switch('guncelleme_denetle', 'desc_update_check')

        self.section('setup_step_reading')
        path = TextField(SETTINGS['tesseract_yolu'], 330)
        self.path_row = self.field('tesseract_yolu', path)
        path.parentWidget().layout().addWidget(button('', lambda: self._browse(path), name='folder'))

        self.section('group_data')
        self.number('gecmis_boyutu', 100, hint='desc_history_size')
        self.action(get_lang('settings_open_folder'), get_lang('open'), lambda: os.startfile(cfg.DATA_DIR),
                    get_lang('desc_folder'), 'folder')
        self.card.add(Row(get_lang('settings_transfer'), box(
            button(get_lang('settings_button_export'), self._export, name='export'),
            button(get_lang('settings_button_import'), self._import, name='import')), get_lang('desc_transfer')))
        self.action(get_lang('settings_reset_title'), get_lang('settings_button_reset'), self._reset, name='reset')
        self.column.addWidget(label(f'SFE {cfg.APP_VERSION}', 'faint', 12), 0, Qt.AlignmentFlag.AlignRight)
        self.changed(('tesseract_yolu',))

    def changed(self, keys):
        if 'tesseract_yolu' in keys:
            found = os.path.isfile(SETTINGS['tesseract_yolu'])
            hint = self.path_row.hint
            hint.setText(get_lang('setup_tesseract_ok' if found else 'ocr_error_yol'))
            hint.setProperty('tone', 'accent' if found else 'danger')
            hint.style().polish(hint)
            hint.show()

    def refresh(self):
        super().refresh()
        self.changed(('tesseract_yolu',))

    def shown(self):
        self.autostart.setChecked(autostart_enabled())

    def _autostart(self, on):
        try:
            set_autostart(on)
        except OSError as e:
            self.autostart.setChecked(not on)
            self.app.toast(str(e))

    def _browse(self, field):
        path, _ = QFileDialog.getOpenFileName(self, 'tesseract.exe', field.text(), 'tesseract.exe (*.exe)')
        if path:
            path = os.path.normpath(path)
            field.set(path)
            self.app.change({'tesseract_yolu': path})

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, get_lang('settings_export_title'), 'sfe.json',
                                              get_lang('settings_export_file_filter'))
        if path:
            self.app.flush()
            ok, error = cfg.export_settings(path)
            self.app.toast(get_lang('settings_export_success') if ok else get_lang('settings_export_error', error=error))

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, get_lang('settings_import_title'), '', get_lang('settings_import_file_filter'))
        if path:
            self.app.replace_settings(lambda: cfg.import_settings(path), 'settings_import_success', 'settings_import_error')

    def _reset(self):
        Confirm(self.window(), get_lang('settings_reset_title'), get_lang('settings_reset_confirm'), get_lang('settings_button_reset'),
                lambda: self.app.replace_settings(cfg.reset_to_defaults, 'settings_reset_done', 'settings_reset_error'))
