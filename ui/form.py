"""Sayfa iskeleti ve ayarlara bağlı alanlar. Her değişiklik `app.change` ile hemen uygulanır; Kaydet düğmesi yoktur."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QLineEdit, QPlainTextEdit, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

import config_manager as cfg
from config_manager import SETTINGS, get_lang
from .widgets import Card, ColorField, Row, Segments, Select, Slider, Stepper, Switch, box, button, label, row_layout

LABELS = {  # ayar anahtarı -> dil dosyasındaki anahtar
    'tesseract_yolu': 'settings_tesseract_path', 'arayuz_dili': 'settings_interface_language', 'tema': 'settings_theme',
    'kontrol_araligi': 'settings_scan_interval', 'kaynak_metin_benzerlik_esigi': 'settings_source_similarity_threshold',
    'akilli_benzerlik': 'settings_smart_similarity', 'kaynak_metin_min_uzunluk': 'settings_source_min_length',
    'yazim_bekleme': 'settings_typing_wait', 'gecmis_boyutu': 'settings_history_size',
    'baslangicta_baslat': 'settings_start_on_launch', 'tepside_baslat': 'settings_start_in_tray',
    'ayrintili_gunluk': 'settings_verbose_log',
    'ceviri_servis': 'settings_translation_service', 'yedek_servis': 'settings_fallback_service',
    'api_anahtari': 'settings_deepl_api_key', 'anahtari_koru': 'settings_protect_key',
    'libretranslate_adresi': 'settings_libre_url', 'kaynak_dil': 'settings_source_language',
    'hedef_dil': 'settings_target_language', 'deepl_uslup': 'settings_formality',
    'baglam_satir_sayisi': 'settings_context_lines', 'onbellek_boyutu': 'settings_cache_size',
    'onbellek_diskte': 'settings_cache_disk', 'isleme_modu': 'settings_ocr_mode', 'ocr_motoru': 'settings_ocr_engine',
    'ocr_guven_esigi': 'settings_ocr_confidence', 'ocr_buyutme': 'settings_ocr_scale',
    'degismeyen_kareyi_atla': 'settings_skip_unchanged', 'otomatik_ters_cevirme': 'settings_ocr_auto_invert',
    'otomatik_ters_cevirme_esigi': 'settings_ocr_auto_invert_threshold', 'esik_degeri': 'settings_ocr_threshold_value',
    'yakalama': 'settings_capture', 'otomatik_profil': 'settings_auto_profile', 'guncelleme_denetle': 'settings_update_check',
    'font_ailesi': 'settings_font_family', 'font_boyutu': 'settings_font_size', 'font_kalin': 'settings_font_bold',
    'font_italik': 'settings_font_italic', 'font_alti_cizili': 'settings_font_underline',
    'font_rengi': 'settings_font_color', 'arka_plan_rengi': 'settings_bg_color', 'arka_plan_goster': 'settings_show_bg',
    'kose_yuvarlama': 'settings_corner', 'kontur_kalinligi': 'settings_outline_width', 'kontur_rengi': 'settings_outline_color',
    'seffaflik': 'settings_opacity', 'konum_modu': 'settings_position', 'ekran_ust_bosluk': 'settings_top_margin',
    'azami_genislik': 'settings_max_width', 'azami_satir': 'settings_max_lines', 'kaynagi_goster': 'settings_show_source',
    'ceviri_omru': 'settings_translation_lifespan', 'kaynak_ekrandayken_goster': 'settings_keep_while_visible',
    'tiklama_gecirgen': 'settings_click_through', 'bolge_gostergesi': 'settings_region_indicator',
    'tarama_arkaplan_opaklik': 'settings_shade_opacity',
    'alan_sec': 'settings_hotkey_select', 'durdur_devam_et': 'settings_hotkey_pause', 'programi_kapat': 'settings_hotkey_exit',
    'anlik_ceviri': 'settings_hotkey_once', 'alan_cevir': 'settings_hotkey_quick', 'ek_alanlar': 'settings_extra_areas', 'katmani_gizle': 'settings_hotkey_overlay', 'gecmisi_ac': 'settings_hotkey_history',
    'sozluk': 'corrections_terms', 'llm_adresi': 'settings_llm_url', 'llm_modeli': 'settings_llm_model',
    'llm_anahtari': 'settings_llm_key', 'llm_notu': 'settings_llm_notes',
    'sesli_oku': 'settings_speak', 'ses_adi': 'settings_voice', 'ses_hizi': 'settings_voice_rate', 'ses_duzeyi': 'settings_voice_volume',
    'sesten_cevir': 'settings_listen', 'konusma_modeli': 'settings_listen_model', 'sesli_oku_degistir': 'settings_hotkey_speak',
    'kaynak_duzeltmeleri': 'corrections_source', 'ceviri_duzeltmeleri': 'corrections_target',
}
SERVICE_NAMES = {'deepl': 'DeepL', 'google': 'Google', 'libretranslate': 'LibreTranslate', 'llm': 'LLM'}
OPTION_PREFIX = {'konusma_modeli': 'opt_listen_', 'tema': 'opt_theme_', 'isleme_modu': 'opt_mode_', 'ocr_motoru': 'opt_engine_', 'yakalama': 'opt_capture_', 'deepl_uslup': 'opt_formality_',
                 'konum_modu': 'opt_position_', 'bolge_gostergesi': 'opt_region_'}


def label_text(key):
    return get_lang(LABELS[key])


def options(key):
    """Şemadaki seçenekler: görünen metin -> değer."""
    return {get_lang(OPTION_PREFIX[key] + value): value for value in cfg.SCHEMA[key].choices}


class TextField(QLineEdit):
    """Yazma bitince (Enter ya da odak kaybı) haber verir."""
    changed = Signal(str)

    def __init__(self, value, width=280, password=False, placeholder=''):
        super().__init__(value)
        self.setFixedWidth(width)
        self.setPlaceholderText(placeholder)
        self._old = value
        if password:
            self.setEchoMode(QLineEdit.EchoMode.Password)
        self.editingFinished.connect(self._finish)

    def _finish(self):
        text = self.text().strip()
        if text != self._old:
            self._old = text
            self.changed.emit(text)

    def set(self, value):
        self._old = value
        self.setText(value)


class TextArea(QPlainTextEdit):
    """Birkaç satırlık metin; yazma durunca haber verir."""
    changed = Signal(str)

    def __init__(self, value, height=84):
        super().__init__(value)
        self.setFixedHeight(height)
        self.setTabChangesFocus(True)
        self._timer = QTimer(self, singleShot=True, interval=700)
        self._timer.timeout.connect(self._finish)
        self._old = value
        self.textChanged.connect(self._timer.start)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._finish()

    def _finish(self):
        self._timer.stop()
        text = self.toPlainText().strip()
        if text != self._old:
            self._old = text
            self.changed.emit(text)

    def set(self, value):
        if value != self._old:
            self._old = value
            self.setPlainText(value)
            self._timer.stop()


class Page(QWidget):
    """Başlık, isteğe bağlı sabit üst alan ve kaydırılan bölümler."""
    title = ''
    EDGE = 36       # kenar boşluğu
    WIDEST = 960    # geniş pencerede satırlar bundan uzun olmaz, içerik ortalanır

    def __init__(self, app):
        super().__init__(objectName='page')
        self.app = app
        self.fields = {}   # ayar anahtarı -> değeri gösteren işlev
        self.card = None
        outer = row_layout(vertical=True, spacing=0, margins=(0, 0, 0, 0))
        self.setLayout(outer)
        self.head = row_layout(label(get_lang(self.title), px=26, weight=600, display=True), None, margins=(36, 40, 36, 14))
        outer.addLayout(self.head)
        self.pinned = row_layout(vertical=True, margins=(36, 4, 36, 12))
        outer.addLayout(self.pinned)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        column = QWidget(objectName='column')
        column.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        self.column = QVBoxLayout(column)
        self.column.setContentsMargins(36, 4, 36, 36)
        self.column.setSpacing(10)
        self.wide = [self.head, self.pinned, self.column]
        self.build()
        self.column.addStretch(1)
        self.scroll.setWidget(column)
        # Kaydırma çubuğu görünmediğinde sağ kenar öbür sayfalarla aynı hizada kalsın
        bar = self.scroll.verticalScrollBar()
        bar.rangeChanged.connect(lambda *_: self._align())
        outer.addWidget(self.scroll, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._align()

    def _align(self):
        side = max(self.EDGE, (self.width() - self.WIDEST) // 2)
        bar = 12 if self.scroll.verticalScrollBar().maximum() else 0
        for layout in self.wide:
            margins = layout.contentsMargins()
            layout.setContentsMargins(side, margins.top(), side - bar if layout is self.column else side, margins.bottom())

    def build(self):
        raise NotImplementedError

    def shown(self):
        """Sayfa açılınca çağrılır."""

    def left(self):
        """Sayfadan çıkılınca ya da pencere gizlenince çağrılır."""

    def refresh(self):
        """Ayarlar başka yerden değişince (tepsi, profil, içe aktarma) alanları günceller."""
        for key, show in self.fields.items():
            show(SETTINGS[key])

    # --- Bölüm ve alan üreticileri ---

    def section(self, title_key):
        if self.column.count():
            self.column.addSpacing(16)
        self.column.addWidget(label(get_lang(title_key), 'muted', 13, 600))
        self.card = Card()
        self.column.addWidget(self.card)
        return self.card

    def bind(self, key, control):
        """Denetimi ayara bağlar."""
        self.fields[key] = control.setChecked if isinstance(control, Switch) else control.set
        signal = control.clicked if isinstance(control, Switch) else control.changed
        signal.connect(lambda value, k=key: self.app.change({k: value}, self))
        return control

    def field(self, key, control, hint='', extra=None, below=False):
        self.bind(key, control)
        control.setAccessibleName(label_text(key))
        shown = box(extra, control) if extra else control
        return self.card.add(Row(label_text(key), shown, get_lang(hint) if hint else '', below))

    def switch(self, key, hint=''):
        return self.field(key, Switch(SETTINGS[key]), hint)

    def select(self, key, choices=None, hint='', width=240, extra=None):
        return self.field(key, Select(options(key) if choices is None else choices, SETTINGS[key], width), hint, extra)

    def segments(self, key, choices=None, hint=''):
        return self.field(key, Segments(options(key) if choices is None else choices, SETTINGS[key]), hint)

    def number(self, key, step=1, unit='', zero=False, hint=''):
        f = cfg.SCHEMA[key]
        low, high = (-9999 if f.lo is None else f.lo), (9999 if f.hi is None else f.hi)
        return self.field(key, Stepper(SETTINGS[key], low, high, step, unit, get_lang('off') if zero else ''), hint)

    def slider(self, key, scale=1, unit='', step=1, hint='', high=None):
        f = cfg.SCHEMA[key]
        return self.field(key, Slider(SETTINGS[key], f.lo, high or f.hi, scale, unit, step), hint)

    def color(self, key):
        return self.field(key, ColorField(SETTINGS[key]))

    def action(self, title, text, on_click, hint='', name=None, kind=''):
        b = button(text, on_click, kind, name)
        self.card.add(Row(title, b, hint))
        return b
