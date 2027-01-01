"""Çeviri katmanı.

Ayarlardaki ve `mss`teki koordinatlar fiziksel pikseldir; Qt ise ekran ölçeğine bölünmüş birim kullanır. Dönüşüm yalnızca
`to_logical` ve `Overlay` içindedir.
"""
import logging
import math
import time
import unicodedata
from collections import ChainMap

import mss
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import QWidget

from config_manager import SETTINGS, extra_regions, save_settings
from core.imaging import region_valid
from core.speakers import name_length
from core.winapi import exclude_from_capture, set_overlay_style

log = logging.getLogger('sfe.katman')
ALIVE_GRACE = 1.0      # kaynak metin son görüldükten sonra çevirinin ekranda kalma payı
COVER_WAIT = 3.0       # çeviri bu sürede gelmezse gerçek altyazının örtüsü kalkar
PAD_X, PAD_Y, GAP = 18, 8, 6
FLAGS = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
         | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)


# --- Ekran ve konum ---

def monitors():
    factory = getattr(mss, 'MSS', None) or mss.mss
    with factory() as sct:
        return [dict(m) for m in sct.monitors]


def monitor_for(settings, all_monitors):
    """Tarama bölgesinin ortasının bulunduğu ekran; bölge yoksa birincil ekran."""
    screens = all_monitors[1:] or all_monitors
    if region_valid(settings):
        x = settings['left'] + settings['width'] // 2
        y = settings['top'] + settings['height'] // 2
        for m in screens:
            if m['left'] <= x < m['left'] + m['width'] and m['top'] <= y < m['top'] + m['height']:
                return m
    return next((m for m in screens if m.get('is_primary') or (m['left'] == 0 and m['top'] == 0)), screens[0])


def main_monitor():
    return monitor_for({'width': 0, 'height': 0}, monitors())


def screen_for(monitor):
    """mss ekranının Qt karşılığı: sol üst köşeleri aynıdır."""
    screens = QGuiApplication.screens()
    return next((s for s in screens if (s.geometry().x(), s.geometry().y()) == (monitor['left'], monitor['top'])),
                QGuiApplication.primaryScreen())


def to_logical(x, y, w, h, screen):
    ratio, origin = screen.devicePixelRatio(), screen.geometry().topLeft()
    return QRect(origin.x() + round((x - origin.x()) / ratio), origin.y() + round((y - origin.y()) / ratio),
                 math.ceil(w / ratio), math.ceil(h / ratio))


def place(size, settings, monitor):
    """Katmanın sol üst köşesi (x, y); her zaman ekranın içinde kalır."""
    w, h = size
    left, top = monitor['left'], monitor['top']
    mode = settings['konum_modu'] if region_valid(settings) else 'serbest'
    if mode == 'serbest':
        x, y = left + (monitor['width'] - w) // 2, top + settings['ekran_ust_bosluk']
    else:
        x = settings['left'] + (settings['width'] - w) // 2
        y = {'bolge_ustu': settings['top'] - h - 8,
             'bolge_alti': settings['top'] + settings['height'] + 8,
             'bolge_uzeri': settings['top'] + (settings['height'] - h) // 2}[mode]
    x = max(left, min(x, left + monitor['width'] - w))
    y = max(top, min(y, top + monitor['height'] - h))
    return x, y


def intersects(x, y, w, h, s):
    return (region_valid(s) and x < s['left'] + s['width'] and s['left'] < x + w
            and y < s['top'] + s['height'] and s['top'] < y + h)


# --- Çizim (görünüm sayfasındaki önizleme de bunu kullanır) ---

def _right_to_left(text):
    return any(unicodedata.bidirectional(c) in ('R', 'AL') for c in text)


class TextBlock:
    """Ortalanmış, gerekirse satırlara bölünen ve konturlanabilen metin."""

    def __init__(self, text, font, width, names=()):
        """names: satır başında ayrı renkle çizilecek adlar ("Mira: ...")."""
        self.font = font
        self.metrics = QFontMetricsF(font)
        self.lines = []  # (metin, genişlik)
        self.marks = {}  # satır sırası -> adın uzunluğu
        for paragraph in text.splitlines() or ['']:
            layout = QTextLayout(paragraph, font)
            layout.setTextOption(QTextOption(Qt.AlignmentFlag.AlignLeft))
            name = 0 if _right_to_left(paragraph) else name_length(paragraph, names)
            if name:
                self.marks[len(self.lines)] = name
            layout.beginLayout()
            while (line := layout.createLine()).isValid():
                line.setLineWidth(width)
                part = paragraph[line.textStart():line.textStart() + line.textLength()].rstrip()
                self.lines.append((part, self.metrics.horizontalAdvance(part)))
            layout.endLayout()
        self.width = max(w for _, w in self.lines)
        self.height = self.metrics.lineSpacing() * len(self.lines)

    def _runs(self, center_x, top, color, name_color):
        """Aynı renkte çizilecek parçalar: (yer, metin, renk)"""
        for i, (text, width) in enumerate(self.lines):
            at = QPointF(center_x - width / 2, top + self.metrics.ascent() + i * self.metrics.lineSpacing())
            name = text[:self.marks.get(i, 0)]
            if name:
                yield at, name, name_color
                at = at + QPointF(self.metrics.horizontalAdvance(name), 0)
            yield at, text[len(name):], color

    def draw(self, p, center_x, top, color, outline, outline_color, name_color=None):
        p.setFont(self.font)
        for at, text, color in self._runs(center_x, top, color, name_color or color):
            if outline:
                path = QPainterPath()
                path.addText(at, self.font, text)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(outline_color), 2 * outline, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                              Qt.PenJoinStyle.RoundJoin))
                p.drawPath(path)
                p.fillPath(path, QColor(color))  # aynı yoldan: harfler konturla birebir örtüşür
            else:
                p.setPen(QColor(color))
                p.drawText(at, text)


class Artwork:
    """Verilen metinlerin ayarlara göre yerleşimi. cover: örtülecek en az boyut (bölgenin üstündeyken)."""

    def __init__(self, items, s, max_width, cover=None):
        self.s, self.cover = s, cover
        font = QFont(s['font_ailesi'])
        font.setPointSizeF(s['font_boyutu'])
        font.setBold(s['font_kalin'])
        font.setItalic(s['font_italik'])
        font.setUnderline(s['font_alti_cizili'])
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        small = QFont(font)
        small.setPointSizeF(max(8, s['font_boyutu'] * 0.65))
        small.setBold(False)
        small.setUnderline(False)
        self.boxes, y = [], 0.0
        for item in items:
            blocks = [TextBlock(item['text'], font, max_width - 2 * PAD_X, item.get('names', ()))]
            if s['kaynagi_goster'] and item['source']:
                blocks.insert(0, TextBlock(item['source'], small, max_width - 2 * PAD_X))
            w = max(b.width for b in blocks) + 2 * PAD_X
            h = sum(b.height for b in blocks) + 2 * PAD_Y
            if cover:
                w, h = max(w, cover[0]), max(h, cover[1])
            self.boxes.append((y, w, h, blocks))
            y += h + GAP
        self.width = math.ceil(max(b[1] for b in self.boxes))
        self.height = math.ceil(y - GAP)

    def draw(self, p, x=0.0, y=0.0, solid=False):
        s = self.s
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for top, w, h, blocks in self.boxes:
            rect = QRectF(x + (self.width - w) / 2, y + top, w, h)
            if s['arka_plan_goster'] or self.cover:
                color = QColor(s['arka_plan_rengi'])
                color.setAlphaF(1.0 if solid else s['seffaflik'])
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(color)
                radius = 0 if solid else min(s['kose_yuvarlama'], h / 2)
                p.drawRoundedRect(rect, radius, radius)
            at = rect.top() + (h - sum(b.height for b in blocks)) / 2
            for i, block in enumerate(blocks):
                if i < len(blocks) - 1:
                    p.setOpacity(p.opacity() * 0.78)
                block.draw(p, rect.center().x(), at, s['font_rengi'], s['kontur_kalinligi'], s['kontur_rengi'], s['isim_rengi'])
                if i < len(blocks) - 1:
                    p.setOpacity(p.opacity() / 0.78)
                at += block.height


def brackets(p, rect, color, length=18, width=3):
    """Vizör köşeleri: programın her yerinde "okunan alan" anlamına gelir."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    n = min(length, rect.width() / 3, rect.height() / 2.5)
    for x, dx in ((rect.left(), n), (rect.right(), -n)):
        for y, dy in ((rect.top(), n), (rect.bottom(), -n)):
            path = QPainterPath(QPointF(x + dx, y))
            path.lineTo(x, y)
            path.lineTo(x, y + dy)
            p.drawPath(path)


# --- Pencereler ---

class _Surface(QWidget):
    """Odak almayan üst pencere. glass: piksel piksel saydam; değilse düz pencere (yakalama dışına alınabilir)."""

    def __init__(self, paint, glass, mouse=None):
        super().__init__(None, FLAGS)
        self.glass, self._paint, self._mouse = glass, paint, mouse
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        if glass:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
            self.setWindowOpacity(0.99)  # katmanlı pencere: tıklama geçirme bunu gerektirir
        self.excluded = False
        if not glass:
            self.excluded = exclude_from_capture(int(self.winId()))

    def put(self, rect, click_through):
        self.setGeometry(rect)
        self.show()
        set_overlay_style(int(self.winId()), click_through)
        self.raise_()
        self.update()

    def paintEvent(self, _event):
        self._paint(QPainter(self), self)

    def mousePressEvent(self, event):
        self._mouse and self._mouse('press', event)

    def mouseMoveEvent(self, event):
        self._mouse and self._mouse('move', event)

    def mouseReleaseEvent(self, event):
        self._mouse and self._mouse('release', event)


class TranslationOverlay:
    def __init__(self, settings=SETTINGS):
        self.s = settings
        self.items = []       # en yenisi başta: {text, source, death, names}
        self._cover = None    # gerçek altyazının ekrandaki yeri (sol, üst, genişlik, yükseklik)
        self.hidden = False   # kullanıcı kısayolla gizledi
        self.glass = _Surface(self._paint, True, self._mouse)
        self.solid = _Surface(self._paint, False, self._mouse)
        self.window = self.glass
        self._art = None
        self._monitors = monitors()
        self._grip = None
        self._ticked = 0.0
        self._timer = QTimer(interval=100)
        self._timer.timeout.connect(self._tick)
        self._fade = QVariantAnimation(duration=140, startValue=0.0, endValue=1.0)
        self._fade.valueChanged.connect(lambda _v: self.window.update())
        self.apply_settings()

    @property
    def texts(self):
        return [item['text'] for item in self.items if not item.get('blank')]

    @property
    def visible(self):
        return self.window.isVisible()

    def apply_settings(self):
        self._monitors = monitors()
        self.redraw()

    def add(self, text, source='', replace=False, life=None, names=()):
        self._drop_blank()
        death = time.monotonic() + (life or self.s['ceviri_omru'])
        if self.items and self.items[0]['text'] == text:
            self.items[0]['death'] = death
            return
        if replace and self.items:
            self.items.pop(0)
        self.items.insert(0, {'text': text, 'source': source, 'death': death, 'names': names})
        self.redraw()
        self._start_timer()

    def _start_timer(self):
        if not self._timer.isActive():
            self._ticked = time.monotonic()
            self._timer.start()

    def cover(self, box, keep):
        """Gerçek altyazı box'ta belirdi: çevirisi gelene kadar üstü boş kutuyla örtülür. keep: eldeki çeviri kalsın."""
        self._cover = box
        if not keep or not self.items:
            self.items = [{'text': '', 'source': '', 'death': time.monotonic() + COVER_WAIT, 'names': (), 'blank': True}]
        self.redraw()
        self._start_timer()

    def _drop_blank(self):
        self.items = [item for item in self.items if not item.get('blank')]

    def uncover(self):
        """Çeviri gelmeyecek: gerçek altyazı yeniden görünsün."""
        self._drop_blank()
        self.redraw()

    def keep_alive(self):
        """Kaynak metin hâlâ ekrandaysa çevirisi de ekranda kalır."""
        if self.items and self.s['kaynak_ekrandayken_goster'] and not self.items[0].get('blank'):
            limit = time.monotonic() + ALIVE_GRACE + self.s['kontrol_araligi']
            self.items[0]['death'] = max(self.items[0]['death'], limit)

    def clear(self):
        self.items.clear()
        self.redraw()

    def set_hidden(self, hidden):
        self.hidden = hidden
        self.redraw()

    def _tick(self):
        now = time.monotonic()
        gap, self._ticked = now - self._ticked, now
        if gap > 0.4:  # arayüz meşguldü: "hâlâ ekranda" haberleri de gecikti
            for item in self.items:
                item['death'] += gap
        alive = [item for item in self.items if item['death'] > now]
        if len(alive) != len(self.items):
            self.items = alive
            self.redraw()
        if not self.items:
            self._timer.stop()

    def _paint(self, p, window):
        if not self._art:
            return
        if window.glass:
            p.setOpacity(self._fade.currentValue() if self._fade.state() == QVariantAnimation.State.Running else 1.0)
            self._art.draw(p)
        else:
            p.fillRect(window.rect(), QColor(self.s['arka_plan_rengi']))
            self._art.draw(p, solid=True)

    def redraw(self):
        s = self.s
        if not self.items or self.hidden:
            self.glass.hide()
            self.solid.hide()
            return
        monitor = monitor_for(s, self._monitors)
        screen = screen_for(monitor)
        ratio = screen.devicePixelRatio()
        over_region = s['konum_modu'] == 'bolge_uzeri' and region_valid(s)
        if over_region and self._cover and intersects(*self._cover, s):
            s = ChainMap(dict(zip(('left', 'top', 'width', 'height'), self._cover)), s)  # bütün alan değil, yalnızca yazı örtülür
        cover = (s['width'] / ratio + 2, s['height'] / ratio + 2) if over_region else None
        items = self.items[:1 if over_region else s['azami_satir']]
        if s['konum_modu'] == 'bolge_ustu':
            items = items[::-1]  # en yenisi altyazıya en yakın dursun
        room = monitor['width'] / ratio * s['azami_genislik'] / 100
        self._art = art = Artwork(items, s, max(room, cover[0]) if cover else room, cover)
        w, h = math.ceil(art.width * ratio), math.ceil(art.height * ratio)
        x, y = place((w, h), s, monitor)
        # Bölgeye değiyorsa program kendi çevirisini okumasın: yakalama dışında kalabilen düz pencereye geçilir.
        window = self.solid if any(intersects(x, y, w, h, r) for r in (SETTINGS, *extra_regions())) else self.glass
        if window is self.solid:
            if not window.excluded:
                log.warning('Katman yakalama dışına alınamadı; bölgenin dışında bir konum seçin')
            # Özgün yazı alttan görünmesin; ama tam opak pencerenin altını Windows çizmez ve yakalama siyah gelir
            window.setWindowOpacity(0.99 if over_region else min(0.99, s['seffaflik']))
        if window is not self.window or not window.isVisible():
            (self.glass if window is self.solid else self.solid).hide()
            self.window = window
            self._fade.start()
        window.put(to_logical(x, y, w, h, screen), s['tiklama_gecirgen'])

    # --- Sürükleme (yalnızca serbest konumda, dikey) ---

    def _mouse(self, kind, event):
        if self.s['konum_modu'] != 'serbest':
            return
        y = event.globalPosition().y()
        if kind == 'press':
            self._grip = y - self.window.y()
        elif self._grip is not None:
            area = self.window.screen().geometry()
            top = int(max(area.top(), min(y - self._grip, area.bottom() + 1 - self.window.height())))
            self.window.move(self.window.x(), top)
            if kind == 'release':
                self._grip = None
                SETTINGS['ekran_ust_bosluk'] = round((top - area.top()) * self.window.screen().devicePixelRatio())
                save_settings()
                self.redraw()
