"""Çizgi simgeler (24x24). Renk ve boyut çağrıldığı anda verilir, bu yüzden iki temada da keskin görünür."""
from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_CORNERS = '<path d="M4 8.5V6.5A2.5 2.5 0 0 1 6.5 4h2M15.5 4h2A2.5 2.5 0 0 1 20 6.5v2M20 15.5v2a2.5 2.5 0 0 1-2.5 2.5h-2M8.5 20h-2A2.5 2.5 0 0 1 4 17.5v-2"/>'
SHAPES = {
    'home': _CORNERS + '<path d="M8 10.5h8M10 14h4"/>',
    'area': _CORNERS,
    'history': '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    'translate': '<path d="M3.5 6.5h9.5M8.2 4.2v2.3M11 6.5c-.9 3.9-3.4 6.6-7 8M5.6 9.2c1.2 2.4 3.2 4 5.8 5M12 20l4.3-10 4.3 10M13.5 16.6h5.6"/>',
    'reading': '<path d="M2.5 12S6 5.8 12 5.8 21.5 12 21.5 12 18 18.2 12 18.2 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    'appearance': '<path d="M5 8V5h14v3M12 5v14M9 19h6"/>',
    'hotkeys': '<rect x="2.5" y="6" width="19" height="12" rx="2.5"/><path d="M6.5 10h.01M10.2 10h.01M13.8 10h.01M17.5 10h.01M8 14h8"/>',
    'corrections': '<path d="M4 7h12M4 12h7M4 17h5M12.5 16.5l2.7 2.7 5.3-5.7"/>',
    'profiles': '<path d="M12 3.8 3.8 8 12 12.2 20.2 8zM4 12.2l8 4.1 8-4.1M4 16.2l8 4.1 8-4.1"/>',
    'general': '<path d="M4 7.5h8.5M17.5 7.5H20M4 16.5h2.5M11.5 16.5H20"/><circle cx="15" cy="7.5" r="2.4"/><circle cx="9" cy="16.5" r="2.4"/>',
    'sound': '<path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z"/><path d="M15.3 9a4.2 4.2 0 0 1 0 6M17.8 6.5a7.8 7.8 0 0 1 0 11"/>',
    'words': '<path d="M5 19V6.5A2.5 2.5 0 0 1 7.5 4H19v13H7.2A2.2 2.2 0 0 0 5 19.2 1.8 1.8 0 0 0 6.8 21H19"/><path d="M9.5 8.5h5.5"/>',
    'subtitles': '<path d="M13.5 3.5h-7v17h11v-13zM13.5 3.5v4h4M9 12.5h6M9 16h3.5"/>',
    'share': '<circle cx="6.5" cy="12" r="2.5"/><circle cx="17" cy="6" r="2.5"/><circle cx="17" cy="18" r="2.5"/><path d="M8.8 10.8l6-3.5M8.8 13.2l6 3.5"/>',
    'play': '<path d="M8 5.6v12.8L18.5 12z" fill="currentColor"/>',
    'pause': '<path d="M8.5 6v12M15.5 6v12" stroke-width="3"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'minus': '<path d="M5 12h14"/>',
    'trash': '<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l.9 12.5h9.2L17.5 7M10.3 11v4.8M13.7 11v4.8"/>',
    'check': '<path d="M5 12.5l4.6 4.6L19 7.5"/>',
    'close': '<path d="M6 6l12 12M18 6 6 18"/>',
    'down': '<path d="M7 10l5 5 5-5"/>',
    'right': '<path d="M10 7l5 5-5 5"/>',
    'arrow': '<path d="M4.5 12h15M13.5 6l6 6-6 6"/>',
    'search': '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.7-4.7"/>',
    'copy': '<rect x="8.5" y="8.5" width="11" height="11" rx="2"/><path d="M15.5 8.5v-2a2 2 0 0 0-2-2h-7a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h2"/>',
    'export': '<path d="M12 15V4.5M8 8.5l4-4 4 4M5 14.5V19h14v-4.5"/>',
    'import': '<path d="M12 4.5V15M8 11l4 4 4-4M5 14.5V19h14v-4.5"/>',
    'alert': '<path d="M12 4.5 3.2 19.3h17.6zM12 10.3v4M12 16.8h.01"/>',
    'folder': '<path d="M3.5 18.5v-12h6l2 2.5h9v9.5z"/>',
    'reset': '<path d="M5 5v4.5h4.5M5.4 9.5A7.5 7.5 0 1 1 4.6 13"/>',
    'hidden': '<path d="M4 4l16 16M9.5 6.2A9 9 0 0 1 12 5.8c6 0 9.5 6.2 9.5 6.2a16 16 0 0 1-3 3.6M6.3 7.6A15.6 15.6 0 0 0 2.5 12S6 18.2 12 18.2a9 9 0 0 0 4-1M10 10a2.8 2.8 0 0 0 4 4"/>',
}
# Uygulama simgesi: altyazı satırlarından bir S; ayrı duran renkli parça çeviridir
LOGO = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256"><defs>
<linearGradient id="g" gradientUnits="userSpaceOnUse" x1="0" y1="8" x2="0" y2="248"><stop offset="0" stop-color="#34343B"/><stop offset="1" stop-color="#17171B"/></linearGradient></defs>
<rect x="8" y="8" width="240" height="240" rx="58" fill="url(#g)"/><g fill="none" stroke-linecap="round" stroke-width="{width}">
<path stroke="{ink}" d="M186 70H104A29 29 0 0 0 104 128H152A29 29 0 0 1 152 186H{cut}"/><path stroke="{accent}" d="M70 186H{end}"/></g></svg>'''


def _render(svg, size, ratio):
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, pixmap.width(), pixmap.height()))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


@lru_cache(maxsize=400)
def _cached(name, color, size, ratio):
    return _render(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" '
                   f'stroke-linecap="round" stroke-linejoin="round">{SHAPES[name].replace("currentColor", color)}</svg>', size, ratio)


def pixmap(name, color, size=18):
    return _cached(name, color, size, QGuiApplication.instance().devicePixelRatio())


def icon(name, color, size=18, gap=0):
    """`gap`: simge ile düğme metni arasına bırakılan boşluk."""
    source = pixmap(name, color, size)
    if not gap:
        return QIcon(source)
    ratio = source.devicePixelRatio()
    wide = QPixmap(round((size + gap) * ratio), round(size * ratio))
    wide.setDevicePixelRatio(ratio)
    wide.fill(Qt.GlobalColor.transparent)
    p = QPainter(wide)
    p.drawPixmap(0, 0, source)
    p.end()
    return QIcon(wide)


def logo_pixmap(size, active=True, ratio=1.0):
    ink, accent = ('#F4F4F6', '#BDEB3D') if active else ('#A6A6AE', '#5C5C66')
    # Küçük boyutta çizgi kalınlaşır, iki parçanın arası açılır
    width, cut, end = (34, 158, 96) if size * ratio <= 24 else (30, 151, 107)
    return _render(LOGO.format(ink=ink, accent=accent, width=width, cut=cut, end=end), size, ratio)


def logo_icon(active=True):
    result = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 256):
        result.addPixmap(logo_pixmap(size, active))
    return result
