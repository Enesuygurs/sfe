"""Panel: okunan alan, son çeviri, diller ve çalışma durumu tek bakışta."""
import html
import os
import re
import time
from urllib.parse import quote, unquote

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

import config_manager as cfg
from config_manager import SETTINGS, get_lang
from core import imaging, listen, rapid
from core.speakers import name_length
from .form import SERVICE_NAMES, Page
from .icons import icon, pixmap
from .pages import Stage, source_options, to_pixmap
from .theme import C, font
from .widgets import Banner, Card, KeyCaps, Segments, Select, button, label, row_layout

RECENT = 4


class PairRow(QWidget):
    """Geçmişteki bir satır: saat, özgün metin, çeviri."""

    def __init__(self, entry):
        super().__init__()
        self.entry = entry
        self.setFixedHeight(58)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _event):
        paint_pair(QPainter(self), QRectF(self.rect()), self.entry)


def paint_pair(p, area, entry):
    p.setFont(font(12))
    p.setPen(QColor(C.faint))
    left = area.left() + 18
    p.drawText(QRectF(left, area.top() + 9, 60, 20), Qt.AlignmentFlag.AlignVCenter,
               time.strftime('%H:%M:%S', time.localtime(entry.start)))
    left += 72
    width = area.right() - left - 18
    for text, y, color, f in ((entry.translation, 8, C.text, font(14, 600)), (entry.source, 29, C.muted, font(13))):
        p.setFont(f)
        p.setPen(QColor(color))
        text = QFontMetrics(f).elidedText(text.replace('\n', ' '), Qt.TextElideMode.ElideRight, int(width))
        p.drawText(QRectF(left, area.top() + y, width, 21), Qt.AlignmentFlag.AlignVCenter, text)


def word_links(text):
    """Her kelimeyi bağlantı yapar; görünüşü düz metinle aynı kalır."""
    parts = re.split(r"(\w+(?:['’-]\w+)*)", text)
    return ''.join(f'<a href="{quote(p)}" style="color:{C.muted};text-decoration:none">{html.escape(p)}</a>' if i % 2 else html.escape(p)
                   for i, p in enumerate(parts))


def named_html(event):
    """Konuşanın adı vurgu rengiyle, çeviri düz."""
    lines = []
    for line in event['text'].split('\n'):
        n = name_length(line, event['names'])
        name = f'<span style="color:{C.accent_text}">{html.escape(line[:n])}</span>' if n else ''
        lines.append(name + html.escape(line[n:]))
    return '<br>'.join(lines)


class HomePage(Page):
    title = 'nav_home'

    def build(self):
        self.banner = None
        self._recent_state = None
        self._timer = QTimer(self, interval=400)
        self._timer.timeout.connect(self._tick)

        card = Card()
        body = QWidget()
        self.stage = Stage(150)
        self.state = label('', 'muted', 13, 600)
        self.source = label('', 'muted', 14, wrap=True)
        self.source.setTextFormat(Qt.TextFormat.RichText)  # kelimeler tıklanabilir; metin word_links'te kaçışlanır
        self.source.linkActivated.connect(self._word_clicked)
        self.translation = label('', px=23, weight=600, wrap=True, display=True)
        self.translation.setMinimumHeight(34)
        self.toggle = button(' ', self.app.toggle_pause, 'primary', 'play')
        self.toggle.setMinimumWidth(130)
        self.keycap = KeyCaps()
        self.area_button = button(get_lang('home_change_area'), self.app.select_area, name='area')
        self.area_mode = Segments({get_lang('area_auto'): True, get_lang('area_manual'): False}, self.app.auto_area())
        self.area_mode.changed.connect(self._area_mode_changed)
        self.stats = label('', 'muted', 12)
        actions = row_layout(self.toggle, self.keycap, None, self.area_button, self.area_mode, spacing=10)
        layout = row_layout(self.stage, vertical=True, spacing=0, margins=(12, 12, 12, 16))
        layout.addSpacing(16)
        layout.addLayout(row_layout(row_layout(self.state, None, self.stats), self.source, self.translation, vertical=True, spacing=5, margins=(8, 0, 8, 0)))
        layout.addSpacing(18)
        layout.addLayout(row_layout(actions, margins=(8, 0, 8, 0)))
        body.setLayout(layout)
        card.add(body)
        self.column.addWidget(card)

        languages = Card()
        line = QWidget()
        arrow = label()
        arrow.setPixmap(pixmap('arrow', C.muted))
        self.source_select = self.bind('kaynak_dil', Select(source_options(), SETTINGS['kaynak_dil'], 190))
        target = self.bind('hedef_dil', Select(cfg.SUPPORTED_TARGET_LANGUAGES, SETTINGS['hedef_dil'], 190))
        service = self.bind('ceviri_servis', Select({v: k for k, v in SERVICE_NAMES.items()}, SETTINGS['ceviri_servis'], 160))
        for control, key in ((self.source_select, 'settings_source_language'), (target, 'settings_target_language'),
                             (service, 'settings_translation_service')):
            control.setAccessibleName(get_lang(key))
            control.setToolTip(get_lang(key))
        line.setLayout(row_layout(self.source_select, arrow, target, None, service, spacing=12, margins=(16, 12, 14, 12)))
        languages.add(line)
        self.quota = label('', 'muted', 12)
        self.quota.setContentsMargins(18, 0, 18, 12)
        self.quota.hide()
        languages.column.addWidget(self.quota)
        self.column.addWidget(languages)

        self.column.addSpacing(12)
        self.column.addLayout(row_layout(label(get_lang('home_recent'), 'muted', 13, 600), None,
                                         button(get_lang('home_all'), self.app.open_history, 'ghost')))
        self.recent = row_layout(vertical=True)
        self.column.addLayout(self.recent)
        self.update_state()

    # --- Durum ---

    def problem(self):
        """Çeviriyi engelleyen ilk eksik: (metin, düğme, işlev) ya da None."""
        if SETTINGS['sesten_cevir'] and not listen.installed(SETTINGS['konusma_modeli'], cfg.DATA_DIR):
            return get_lang('listen_missing'), get_lang('error_fix'), lambda: self.app.show_page('sound')
        ready = SETTINGS['sesten_cevir'] or self.app.reader.ready_without_tesseract(SETTINGS)
        if not ready and not os.path.isfile(SETTINGS['tesseract_yolu']):
            return get_lang('ocr_error_yol'), get_lang('error_fix'), lambda: self.app.show_page('general')
        if not ready and SETTINGS['kaynak_dil'] not in self.app.installed_languages():
            return get_lang('ocr_error_dil'), get_lang('error_fix'), lambda: self.app.show_page('translation')
        if SETTINGS['ceviri_servis'] == 'deepl' and not SETTINGS['api_anahtari']:
            return get_lang('translation_error_anahtar'), get_lang('error_fix'), lambda: self.app.show_page('translation')
        return self.app.notice

    def update_state(self):
        paused, region, auto = self.app.pipeline.paused, self.app.can_run(), self.app.auto_area()
        problem = self.problem()
        if self.banner:
            self.banner.deleteLater()
            self.banner = None
        if problem:
            self.banner = Banner(*problem)
            self.column.insertWidget(0, self.banner)
        self.toggle.setText(get_lang('home_start' if paused else 'menu_pause'))
        self.toggle.setIcon(icon('play' if paused else 'pause', C.accent_ink, gap=5))
        self.toggle.setVisible(region)
        self.area_button.setText(get_lang('home_change_area' if region else 'menu_select_area'))
        self.area_button.setProperty('kind', '' if region else 'primary')
        self.area_button.setIcon(icon('area', C.text if region else C.accent_ink, gap=5))
        self.area_button.style().polish(self.area_button)
        self.area_button.setVisible(not auto)
        self.area_mode.set(auto)
        self.area_mode.setVisible(rapid.installed())
        self.keycap.set(SETTINGS['durdur_devam_et' if region else 'alan_sec'])
        if paused:
            self.app.last_event = None
        self.show_quota()
        self._show_texts()
        self._tick()

    def _area_mode_changed(self, auto):
        if auto:
            self.app.find_area()
        else:
            self.app.select_area()  # vazgeçilirse otomatik kalır: update_state anahtarı geri alır

    def show_quota(self):
        usage = self.app.quota if SETTINGS['ceviri_servis'] == 'deepl' and SETTINGS['api_anahtari'] else None
        self.quota.setVisible(bool(usage))
        if usage:
            used, limit = usage
            self.quota.setText(get_lang('quota_line', used=f'{used:,}'.replace(',', ' '), limit=f'{limit:,}'.replace(',', ' '),
                                        percent=round(100 * used / limit)))

    def _show_texts(self):
        paused, region = self.app.pipeline.paused, self.app.can_run()
        last = self.app.last_event
        seeking = self.app.auto_area() and not SETTINGS['sesten_cevir'] and not imaging.region_valid(SETTINGS)
        self.state.setText(get_lang('home_no_region' if not region else 'home_paused' if paused else 'home_seeking' if seeking else 'home_running'))
        self.state.setProperty('tone', 'muted' if paused else 'accent')
        self.state.style().polish(self.state)
        self.source.setText(word_links(last['source']) if last else '')
        self.source.setVisible(bool(last))
        named = bool(last and last.get('names'))
        self.translation.setTextFormat(Qt.TextFormat.RichText if named else Qt.TextFormat.PlainText)
        self.translation.setText(named_html(last) if named else last['text'] if last else
                                 get_lang('home_no_region_desc' if not region else 'home_auto_ready' if paused and seeking else 'home_seeking_desc' if seeking else 'home_ready' if paused else 'home_listening' if SETTINGS['sesten_cevir'] else 'home_waiting'))
        self.translation.setFont(font(23, 600, True) if last else font(16, 400))

    def _word_clicked(self, link):
        if self.app.last_event:
            self.app.look_up(unquote(link), self.app.last_event)

    def on_translation(self, event):
        self.app.last_event = event
        if self._timer.isActive():
            self._show_texts()
            self._tick()

    def changed(self, _keys):
        self.update_state()

    def refresh(self):
        super().refresh()
        self.update_state()

    def shown(self):
        self.source_select.set_options(source_options(), SETTINGS['kaynak_dil'])
        self._timer.start()
        self.update_state()
        self.app.refresh_quota()

    def left(self):
        self._timer.stop()

    def _tick(self):
        if imaging.region_valid(SETTINGS):
            try:
                self.stage.show_image(to_pixmap(imaging.grab(imaging.region_of(SETTINGS))))
            except Exception:  # ekran kilitli ya da çözünürlük değişiyor
                self.stage.show_image(None)
        else:
            self.stage.show_image(None, get_lang('home_auto_area' if self.app.auto_area() else 'home_no_region'))
        self._show_stats()
        self._show_recent()

    def _show_stats(self):
        result, parts = self.app.pipeline.last_read, []
        if result and result.text and not self.app.pipeline.paused:
            parts.append(get_lang('stat_read', ms=round(result.ms), confidence=round(result.confidence)))
            last = self.app.last_event
            if last:
                if last.get('service') not in (None, SETTINGS['ceviri_servis']):
                    parts.append(SERVICE_NAMES[last['service']])  # öbür hizmete geçildi
                parts.append(get_lang('stat_cached') if last.get('cached') else
                             get_lang('stat_translated', ms=round(last.get('ms', 0))))
        self.stats.setText('   ·   '.join(parts))

    def _show_recent(self):
        entries = self.app.history.entries()[-RECENT:][::-1]
        state = [(e.start, e.source, e.translation) for e in entries]
        if state == self._recent_state:
            return
        self._recent_state = state
        while self.recent.count():
            self.recent.takeAt(0).widget().deleteLater()
        card = Card()
        for entry in entries:
            card.add(PairRow(entry))
        if not entries:
            empty = label(get_lang('home_recent_empty'), 'faint', 13)
            empty.setContentsMargins(18, 18, 18, 18)
            card.column.addWidget(empty)
        self.recent.addWidget(card)
