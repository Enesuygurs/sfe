"""Altyazının yerini kendiliğinden bulma.

Önce videonun yeri bulunur (video.py); sayfadaki listeler, sohbet ve menüler böylece hiç aranmaz.
Seeker: videodaki satırları izler. Aynı yerde belirip değişen yazı altyazıdır; hiç değişmeyen yazılar (menü, logo, gösterge)
ve kayan yazılar elenir.
AutoArea: öndeki pencereyi Seeker'a verir; bulunan alanı pencereyle birlikte taşır, gerekince genişletir, yazı gelmez olunca
yeniden arar ve programların alanlarını hatırlar.
"""
import json
import logging
import os
import statistics
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from . import rapid, winapi
from .textutil import is_growing, similarity
from .video import VideoArea

log = logging.getLogger('sfe.alan')
# Tarayıcıda videonun yeri sayfadan sayfaya değişir; alan hatırlanmaz, her seferinde bulunur
BROWSERS = {'chrome.exe', 'msedge.exe', 'firefox.exe', 'opera.exe', 'opera_gx.exe', 'brave.exe', 'vivaldi.exe', 'browser.exe', 'arc.exe'}
TOP = 0.35             # pencerenin bundan yukarısına bakılmaz
VIDEO_TOP = 0.45       # videonun bundan yukarısına bakılmaz
BELOW = 0.2            # altyazı videonun altındaki siyah bantta da olabilir (video yüksekliğine oranı)
PAGE_LINES = 14        # bundan çok satır varsa ekranda film değil, düz yazı vardır
MAX_BLOCKS = 6         # bir karede okunacak en çok öbek
TICK = 0.25            # pencere denetimi (s)
SEARCH = 0.8           # arama sırasında iki kare arası
SLOW_SEARCH = 1.5      # elde bir alan varken arka planda arama
REFINE = 2.0           # bulunan alanın taşma denetimi; taşma olmadıkça dört katına kadar seyrekleşir
VERIFY = 4.0           # bulunan alanın doğruluğu arka planda yeniden sınanır
VERIFY_FOR = 90.0      # tam ekranda bu süre boyunca, sayfa içindeki videoda sürekli
IDLE = 30.0            # bu kadar süre yeni satır okunmazsa yeniden aranır
SILENT = 8.0           # eldeki alanda bu kadar süre yeni yazı çıkmadıysa başka yerdeki altyazıya geçilir
FORGET = 20.0          # bu kadar süre görülmeyen yer unutulur
BURST = 2.5            # bu süre içinde
MOVED_ROWS = 4         # bir karede bundan çok satır yer değiştirirse de öyledir
BURST_SPOTS = 3        # bundan çok yerde yazı değişirse jenerik ya da kayan sayfadır
UNREADABLE = {'jpn', 'kor', 'ara'}  # modelin harflerini okuyamadığı diller


# --- Satırlar ve öbekler ---

def merge_rows(boxes):
    """Aynı satırın parçalarını birleştirir: [(x, y, w, h)]"""
    rows = []
    for x, y, w, h in sorted(boxes, key=lambda b: b[0]):
        for row in rows:
            rx, ry, rw, rh = row
            if (abs((y + h / 2) - (ry + rh / 2)) < 0.5 * min(h, rh) and 0.6 < h / rh < 1.7 and x - (rx + rw) < 1.5 * max(h, rh)):
                top, bottom = min(y, ry), max(y + h, ry + rh)
                row[:] = [rx, top, max(x + w, rx + rw) - rx, bottom - top]
                break
        else:
            rows.append([x, y, w, h])
    return sorted((tuple(r) for r in rows), key=lambda r: r[1])


def blocks(rows):
    """Alt alta duran, birbirine yakın boydaki satırlar. Üç satırdan uzun öbek altyazı değildir."""
    groups = []
    for row in rows:
        for group in groups:
            last = group[-1]
            overlap = min(row[0] + row[2], last[0] + last[2]) - max(row[0], last[0])
            if 0 <= row[1] - last[1] - 0.5 * last[3] and row[1] - (last[1] + last[3]) < 0.9 * row[3] and overlap > 0 \
                    and 0.6 < row[3] / last[3] < 1.7:
                group.append(row)
                break
        else:
            groups.append([row])
    return [g for g in groups if len(g) <= 3]


@dataclass
class Spot:
    """Ekranda yazı görülen bir yer."""
    top: float
    bottom: float
    center: float
    height: float          # satır yüksekliği
    texts: list = field(default_factory=list)   # farklı metinler
    widths: list = field(default_factory=list)
    extent: tuple = ()     # görülen satırların tamamı: sol, üst, sağ, alt
    last_seen: float = 0.0
    place: tuple = ()      # son görüldüğü sınırlar
    lines: tuple = ()      # son görülen satırların yerleri
    centers: list = field(default_factory=list)
    times: list = field(default_factory=list)    # yeni metinlerin zamanı


def extent_of(group):
    return (min(r[0] for r in group), min(r[1] for r in group), max(r[0] + r[2] for r in group), max(r[1] + r[3] for r in group))


def union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])) if a else b


def text_box(image):
    """Küçük görüntüdeki altyazının tamamını örten (x, y, w, h); yazı yoksa None."""
    rows = merge_rows(rapid.shared().detect(image))
    if not rows:
        return None
    group = max(blocks(rows) or [rows], key=lambda g: sum(r[2] * r[3] for r in g))
    left, top, right, bottom = extent_of(group)
    line = statistics.median(r[3] for r in group)
    return round(left - 0.5 * line), round(top - 0.3 * line), round(right - left + line), round(bottom - top + 0.6 * line)


def region_around(extent, line, size, video=None):
    """Görülen satırların çevresi, pencereye göre (left, top, width, height).

    Ortalı altyazıda videonun %70'i kadar geniş; başka yerde görülenin bir buçuk katı.
    Tek satır görüldüyse üstüne bir satır daha sığar.
    """
    width, height = size
    left, top, right, bottom = extent
    if bottom - top < 1.8 * line:
        top -= 1.3 * line
    edge_l, edge_t, edge_r, edge_b = video or (0, 0, width, height)
    middle, room = (edge_l + edge_r) / 2, edge_r - edge_l
    center, half = (left + right) / 2, (right - left) / 2
    if video and abs(center - middle) < 0.15 * room:
        # sola dayalı akan altyazı sağa doğru uzar: uzak kenarın simetriği de alınır
        center, half = middle, max(0.35 * room, middle - left + line, right - middle + line)
    elif abs(center - middle) < 0.06 * room:
        center, half = middle, max(0.35 * room, half + abs(center - middle) + line)
    else:
        half = max(1.5 * half, half + 3 * line)
    top, bottom = max(0, top - 0.5 * line), min(height, bottom + 0.5 * line)
    inside = edge_l <= extent[0] and extent[2] <= edge_r
    left, right = max(edge_l if inside else 0, center - half), min(edge_r if inside else width, center + half)
    if extent[3] <= edge_b:
        bottom = min(bottom, max(edge_b, extent[3] + 0.2 * line))  # videonun altındaki başlık alana girmesin
    return round(left), round(top), round(right - left), round(bottom - top)


def _was_there(row, before):
    """Önceki karede de aynı yerde bir satır var mıydı?"""
    return any(abs(row[1] - b[1]) < 0.4 * row[3] and abs(row[0] + row[2] / 2 - b[0] - b[2] / 2) < row[3] for b in before)


def _letters(text):
    """Harf sayısı; Çince ve Japonca imler iki harf sayılır."""
    return sum(1 + (c >= '\u3000') for c in text if c.isalpha())


def _places(recent, height):
    """Değişmelerin kaç ayrı yükseklikte olduğu."""
    return len({round(bottom / (0.03 * height)) for _, bottom in recent})


class Seeker:
    def __init__(self):
        self.reset()

    def reset(self):
        self.spots = []
        self.frames = 0
        self.rows = []      # önceki karedeki satırlar
        self.recent = []    # son değişmeler: (zaman, alt kenar)
        self.best = None    # bulunan yer
        self.sure = False   # bulunan yerde en az iki farklı yazı görüldü mü

    def _restart(self, rows):
        recent = self.recent
        self.reset()
        self.recent, self.rows, self.frames = recent, rows, 1

    def _spot(self, group, now):
        left, top, right, bottom = extent_of(group)
        center, line = (left + right) / 2, statistics.median(r[3] for r in group)
        for spot in self.spots:
            near = min(abs(bottom - spot.bottom), abs(top - spot.top)) < 0.8 * line
            same_left = spot.place and abs(left - spot.place[0]) < 0.8 * line  # kelime kelime yazılan, sola dayalı altyazı
            if near and (same_left or abs(center - spot.center) < max(1.0 * line, 0.04 * self.width)) and 0.65 < line / spot.height < 1.5:
                spot.top, spot.bottom, spot.last_seen = top, bottom, now
                return spot, False
        spot = Spot(top, bottom, center, line, last_seen=now)
        self.spots.append(spot)
        return spot, True

    def step(self, boxes, size, read, now, video=None):
        """boxes: bu karedeki yazıların [(x, y, w, h)] yerleri (pencereye göre). read(öbek) -> metin ya da ''.

        video: videonun (sol, üst, sağ, alt) sınırları; bilinmiyorsa None.
        Altyazı bulunduysa pencereye göre (left, top, width, height), yoksa None.
        """
        self.width, height = size
        self.frames += 1
        self.spots = [s for s in self.spots if now - s.last_seen < FORGET]
        rows = merge_rows(boxes)
        before, self.rows = self.rows, rows
        floor = TOP * height
        if video:
            left, top, right, bottom = video
            floor, ceiling = top + VIDEO_TOP * (bottom - top), bottom + BELOW * (bottom - top)

            def watched(rows):
                return [r for r in rows if left < r[0] + r[2] / 2 < right and floor < r[1] + r[3] / 2 < ceiling]
            rows, before = watched(rows), watched(before)
        moved = sum(not _was_there(r, before) for r in rows)
        if self.frames > 1 and moved > max(MOVED_ROWS, 0.6 * len(rows)):
            if not video:
                self._restart(self.rows)  # başka bir ekran; videonun içindeyse yalnızca sahne değişmiştir
            return None
        page = len(rows) > PAGE_LINES
        parts = [rows]
        if video:  # videonun altındaki başlık, altyazıyla aynı öbeğe girmesin
            parts = [[r for r in rows if r[1] + r[3] / 2 <= bottom], [r for r in rows if r[1] + r[3] / 2 > bottom]]
        chosen = [g for part in parts for g in blocks(part)
                  if all(0.012 < r[3] / height < 0.1 for r in g) and g[0][1] + g[0][3] / 2 > floor and max(r[2] for r in g) > 2 * g[0][3]]
        events, standing = [], None
        edge = video[3] if video else height  # önce videonun içi, sonra altı; ikisinde de en alttan başlanır
        for group in sorted(chosen, key=lambda g: (g[0][1] > edge, -extent_of(g)[3]))[:MAX_BLOCKS]:
            place = extent_of(group)
            lines = tuple(n for x, y, w, h in group for n in (x, y, x + w, y + h))
            if self.waiting(group, video) and not events:
                standing = group
            same = next((s for s in self.spots if len(s.lines) == len(lines) and max(abs(a - b) for a, b in zip(s.lines, lines)) < 0.1 * group[0][3]), None)
            if same:
                same.last_seen = now
                continue  # kıpırdamayan yazı yeniden okunmaz
            text = read(group)
            if _letters(text) < 4:
                continue
            spot, fresh = self._spot(group, now)
            spot.place, spot.lines = place, lines
            old = spot.texts[-1] if spot.texts else ''
            if old and (similarity(old, text) > 0.6 or is_growing(text, old) or is_growing(old, text)):
                continue  # aynı yazı ya da harf harf yazılıyor
            extent = extent_of(group)
            spot.texts.append(text)
            spot.widths.append(extent[2] - extent[0])
            spot.extent = union(spot.extent, extent)
            spot.centers.append((extent[0] + extent[2]) / 2)
            spot.times.append(now)
            if old or not all(_was_there(r, before) for r in group):  # ilk kez okunan ama zaten duran yazı değişme değildir
                events.append((spot, fresh, text))
        if self.frames > 1:
            self.recent = [r for r in self.recent if now - r[0] < BURST] + [(now, e[0].bottom) for e in events]
            if len(events) > 2 or _places(self.recent, height) > BURST_SPOTS:
                if not video:
                    self._restart(self.rows)  # her yerde yazı değişiyor: kayan sayfa, jenerik ya da yeni ekran
                return None
        found = [e for e in events if self._accept(*e, page, height, video)]
        if not found:
            return self._standing(standing, size, video)
        spot = max(found, key=lambda e: (len(e[2].split()) >= 3, min(len(e[0].texts), 3), e[0].bottom))[0]  # cümle, en çok değişen, en alttaki
        self.sure = len(spot.texts) > 1
        self.best = spot
        return region_around(spot.extent, spot.height, size, video)

    @staticmethod
    def waiting(group, video):
        """Sayfa içindeki videonun altında, tam ortada duran satırlar mı? (arama başladığında ekranda olan altyazı)"""
        if not video:
            return False
        left, top, right, bottom = video
        x1, y1, x2, y2 = extent_of(group)
        return abs((x1 + x2 - left - right) / 2) < 0.02 * (right - left) and top + 0.75 * (bottom - top) < y1 and y2 <= bottom

    def _standing(self, group, size, video):
        """Değişmesi beklenmeden, geçici olarak kabul edilen altyazı; daha iyi bir yer çıkana kadar arama sürer."""
        if self.best or not group or not video or (video[2] - video[0]) * (video[3] - video[1]) > 0.8 * size[0] * size[1]:
            return None
        lines = tuple(n for x, y, w, h in group for n in (x, y, x + w, y + h))
        spot = next((s for s in self.spots if s.lines and len(s.lines) == len(lines)
                     and max(abs(a - b) for a, b in zip(s.lines, lines)) < 0.1 * group[0][3]), None)
        if not spot or not spot.texts or len(spot.texts[-1].split()) < 3:
            return None
        self.sure, self.best = False, spot
        return region_around(spot.extent, spot.height, size, video)

    def activity(self, area, now, span=40):
        """Alanın içindeki yerde son `span` saniyede kaç farklı yazı görüldü?"""
        return max((sum(now - t < span for t in s.times) for s in self.spots
                    if area[0] <= s.center <= area[0] + area[2] and area[1] <= (s.top + s.bottom) / 2 <= area[1] + area[3]), default=0)

    def _accept(self, spot, fresh, text, page, height, video):
        if not video and page:
            # Hareketli görüntü yok, ekran yazı dolu: yalnızca farklı uzunlukta ama aynı yere ortalanan satırlar altyazıdır
            return (len(spot.texts) >= 3 and max(spot.centers) - min(spot.centers) < 0.6 * spot.height
                    and max(spot.widths) - min(spot.widths) > 1.5 * spot.height)
        left, top, right, bottom = video or (0, 0, self.width, height)
        middle = (spot.extent[0] + spot.extent[2]) / 2
        off_center = abs(middle - (left + right) / 2) / (right - left)
        usual = statistics.median_low(spot.centers)
        aligned = [(w, t) for c, w, t in zip(spot.centers, spot.widths, spot.texts) if abs(c - usual) < 0.4 * spot.height]
        enough = 2 if all(len(t.split()) >= 3 for _, t in aligned) else 3
        if len(aligned) >= max(enough, 0.6 * len(spot.texts)) \
                and max(w for w, _ in aligned) - min(w for w, _ in aligned) > 1.5 * spot.height:
            return True  # farklı uzunlukta, hep aynı yere ortalanan satırlar: videonun sınırı yanlış bilinse de altyazıdır
        if len(spot.texts) >= (3 if page else 2):
            return off_center < 0.12
        # İlk altyazı: daha önce boş olan yerde, ortada ve altta bir cümle belirdi
        enough = len(text.split()) >= 2 or _letters(text) >= 8
        return fresh and not page and self.frames > 2 and off_center < 0.04 and spot.top > top + 0.6 * (bottom - top) and enough


# --- Görüntüden satırlara ---

class Eyes:
    """Yazı algılama ve okuma. Ortak RapidOCR modeli kullanılır."""
    def __init__(self, language='eng'):
        self.language = language
        self._widths = []

    def boxes(self, image):
        return rapid.shared().detect(image)

    def _shape(self, group):
        """Okunamayan dilde metnin yerine geçen iz: satır genişlikleri değişince yazı değişmiş sayılır."""
        width, line = sum(r[2] for r in group), group[0][3]
        if width < 3 * line:
            return ''
        known = next((i for i, w in enumerate(self._widths) if abs(w - width) < 0.4 * line), None)
        if known is None:
            known = len(self._widths)
            self._widths.append(width)
        return chr(0x4E00 + known % 20000) * 8

    def read(self, image, group):
        if self.language in UNREADABLE:
            return self._shape(group)
        low = 60 if self.language in rapid.LANGUAGES else 25  # model dili bilmiyorsa da yazının değiştiğini görür
        texts = []
        for x, y, w, h in group:
            pad = round(0.2 * h)
            part = image[max(0, round(y) - pad):round(y + h) + pad, max(0, round(x) - pad):round(x + w) + pad]
            text, score = rapid.shared().recognise(part) if part.size else ('', 0)
            if score >= low:
                texts.append(text)
        return ' '.join(texts)


# --- Pencereyi izleme ---

class AreaMemory:
    """Programların altyazı alanları: program ve pencere boyutuna göre."""

    def __init__(self, path):
        self.path = path
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
            self.items = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self.items = {}

    @staticmethod
    def _key(exe, size):
        return f'{exe} {size[0]}x{size[1]}'

    def get(self, exe, size):
        if exe in BROWSERS:
            return None
        area = self.items.get(self._key(exe, size))
        valid = isinstance(area, list) and len(area) == 4 and all(isinstance(n, int) for n in area)
        return tuple(area) if valid and area[2] >= 10 and area[3] >= 10 else None

    def put(self, exe, size, area):
        key = self._key(exe, size)
        if not exe or exe in BROWSERS or self.items.get(key) == list(area):
            return
        self.items.pop(key, None)
        self.items[key] = list(area)
        for old in list(self.items)[:-200]:
            del self.items[old]
        try:
            temp = self.path + '.tmp'
            with open(temp, 'w', encoding='utf-8') as f:
                json.dump(self.items, f, indent=1, ensure_ascii=False)
            os.replace(temp, self.path)
        except OSError as e:
            log.warning('Alan kaydedilemedi: %s', type(e).__name__)


class AutoArea:
    """on_region(bölge ya da None): None, altyazı alanının şu an görünmediğini ya da henüz bulunmadığını söyler.

    last_text: taramanın okuduğu son metni veren işlev.
    """

    def __init__(self, grab, on_region, last_text, memory, language=lambda: 'eng', windows=winapi, eyes=None):
        self.grab, self.on_region, self.last_text, self.memory = grab, on_region, last_text, memory
        self.language, self.windows, self.eyes = language, windows, eyes
        self.seeker = Seeker()
        self.video = VideoArea()
        self.stats = {'arama': 0, 'sure': 0.0}
        self._thread = None
        self._stop = threading.Event()
        self._held = threading.Event()   # kullanıcı ekranda yer seçiyor
        self._clear()

    def _clear(self):
        self.window = None       # izlenen pencere
        self.place = None        # pencerenin ekrandaki yeri
        self.area = None         # altyazı alanı, pencereye göre
        self.confirmed = False   # alanda gerçekten altyazı görüldü mü
        self.sent = None
        self._line = 0.0
        self._text, self._text_time = '', 0.0
        self._next_search = self._next_refine = 0.0
        self._calm = 0           # art arda taşmasız denetim sayısı
        self._sight = None       # Eyes; dil değişince yenilenir
        self._frame = None
        self._candidate = None   # aramanın sürdüğü pencere
        self._found_time = 0.0
        self.seeker.reset()
        self.video.reset()

    # --- Açma / kapama ---

    @property
    def running(self):
        return self._thread is not None

    def hold(self, on):
        (self._held.set if on else self._held.clear)()

    def start(self):
        if self._thread:
            return
        self._stop = threading.Event()
        self._clear()
        self._thread = threading.Thread(target=self._loop, args=(self._stop,), name='alan_bulma', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread = None

    def _loop(self, stop):
        while not stop.wait(TICK):
            if self._held.is_set():
                continue
            try:
                self.tick(time.monotonic(), stop)
            except Exception as e:  # pencere kapandı, ekran kilitlendi
                log.warning('Alan aranamadı: %s', type(e).__name__, exc_info=log.isEnabledFor(logging.DEBUG))
                stop.wait(1)

    def _send(self, region, stop=None):
        if region != self.sent and not (stop and stop.is_set()):
            self.sent = region
            self.on_region(region)

    # --- Her tık ---

    def tick(self, now, stop=None):
        text = self.last_text()
        if text and text != self._text:
            self._text, self._text_time = text, now
        front = self.windows.target_window(self.window)
        if self.window is not None:
            self._follow(front, now, stop)
        idle = self.window is None or not self.confirmed or now - self._text_time > IDLE
        hidden = self.window is not None and self.sent is None
        verify = not self.video.full or now - self._found_time < VERIFY_FOR
        if (idle or hidden or verify) and front and now >= self._next_search:
            self._next_search = now + (SEARCH if not self.sent else SLOW_SEARCH if idle else VERIFY)
            self._search(front, now, stop)
        elif self.sent and self._text and now >= self._next_refine:
            self._calm = 0 if self._refine(stop) else min(self._calm + 1, 3)
            self._next_refine = now + REFINE * (1 + self._calm)

    def _follow(self, front, now, stop):
        """Pencere taşındıysa alanı da taşır; kapandıysa, küçültüldüyse ya da örtüldüyse taramayı bekletir."""
        place = self.windows.window_area(self.window)
        if not place or place[2:] != self.place[2:]:
            if place or not self.windows.is_open(self.window):  # boyutu değişti ya da kapandı: alan artık geçersiz
                self._lose(stop)
                if place:
                    self._adopt(front or self.window, now, stop)
            else:
                self._send(None, stop)
            return
        if place != self.place:
            self.place = place
            self._send(None, stop)  # sürüklenirken okunmaz
            return
        region = self._absolute()
        self._send(None if self.windows.covered(self.window, region) else region, stop)

    def _eyes(self):
        language = self.language()
        if self.eyes is None and (self._sight is None or self._sight.language != language):
            self._sight = Eyes(language)
        return self.eyes or self._sight

    def in_place(self):
        """Taramadan hemen önce sorulur: pencere hâlâ son bilinen yerinde ve açıkta mı?"""
        window, place, region = self.window, self.place, self.sent
        if not self.running or window is None:
            return True
        return bool(region) and self.windows.window_area(window) == place and not self.windows.covered(window, region)

    def _absolute(self):
        return {'left': self.place[0] + self.area[0], 'top': self.place[1] + self.area[1], 'width': self.area[2], 'height': self.area[3]}

    def _lose(self, stop):
        self.window = self.area = self.place = None
        self.confirmed = False
        self._send(None, stop)

    def _adopt(self, window, now, stop):
        """Bu programın alanı daha önce bulunduysa hemen kullanılır; altyazı görülene kadar arama da sürer."""
        place = self.windows.window_area(window)
        known = place and self.memory.get(self.windows.program_of(window), place[2:])
        if known and abs(known[0] + known[2] / 2 - place[2] / 2) < 0.15 * place[2]:
            self._take(window, place, known, False, now, stop)
            return True
        return False

    def _take(self, window, place, area, confirmed, now, stop):
        self.window, self.place, self.area, self.confirmed = window, place, area, confirmed
        self._text, self._text_time, self._next_refine = self.last_text(), now, now + REFINE
        self._found_time = now
        self._send(self._absolute(), stop)
        if confirmed:
            self._remember()

    def _remember(self):
        """Sayfa içindeki videonun yeri her sayfada başkadır; yalnızca pencereyi dolduran oyun ve filmler hatırlanır."""
        if self.video.full:
            self.memory.put(self.windows.program_of(self.window), self.place[2:], self.area)

    def _search(self, window, now, stop):
        if window != self._candidate:
            self._candidate, self._frame = window, None
            self.seeker.reset()
            self.video.reset()
            if window != self.window and self._adopt(window, now, stop):
                return
        place = self.windows.window_area(window)
        if not place:
            return
        begin = time.perf_counter()
        width, height = place[2:]
        whole = self.grab({'left': place[0], 'top': place[1], 'width': width, 'height': height})
        small = whole[::8, ::8, :3].astype(np.int16)
        if self._frame is not None and self._frame.shape == small.shape and np.abs(small - self._frame).max() < 12:
            return  # görüntü aynı
        self._frame = small
        masks = [(l - place[0], t - place[1], w, h) for l, t, w, h in self.windows.own_areas()]
        left, skip, right, bottom = self._search_part(width, height)
        image = whole[skip:bottom, left:right]
        eyes = self._eyes()
        boxes = [(x + left, y + skip, w, h) for x, y, w, h in eyes.boxes(image)]
        moved = self.video.update(whole, [*boxes, *masks])
        if moved:
            self.seeker.reset()
            if window == self.window:
                log.info('Sayfa değişti, altyazı yeniden aranıyor')
                self._lose(stop)
            return
        boxes = [b for b in boxes if not any(_touch(b, m) for m in masks)]  # kendi pencerelerimiz ve çevirimiz
        found = self.seeker.step(boxes, (width, height), lambda g: eyes.read(image, [(x - left, y - skip, w, h) for x, y, w, h in g]), now,
                                 self.video.rect)
        self.stats['arama'] += 1
        self.stats['sure'] += time.perf_counter() - begin
        if not found or (stop and stop.is_set()):
            return
        if window == self.window and self.area and _inside(found, self.area):
            if not self.seeker.sure and self.memory.get(self.windows.program_of(window), place[2:]) != self.area:
                return
            self.confirmed, self._text_time = True, now  # bilinen alan doğru
            self._remember()
            return
        if window == self.window and self.confirmed and now - self._text_time < IDLE:
            there = self.seeker.activity(found, now)
            silent = there >= 2 and not self.seeker.activity(self.area, now, SILENT)  # reklam bitti, asıl video başladı
            if not silent and (there < 3 or there <= 1.5 * self.seeker.activity(self.area, now)):
                return  # eldeki alan çalışıyor; ancak başka yer açıkça daha çok altyazıya benziyorsa bırakılır
        log.info('Altyazı alanı bulundu')
        # İlk yazıda hemen çevrilir; ikinci yazı da aynı yerde çıkana kadar daha iyi bir yer aranır
        self._take(window, place, found, self.seeker.sure, now, stop)

    def _search_part(self, width, height):
        """Yazı aranacak bölüm: video biliniyorsa onun alt yarısı, bilinmiyorsa pencerenin altı."""
        if not self.video.rect:
            return 0, int(height * TOP), width, height
        left, top, right, bottom = self.video.rect
        side, tall = round(0.02 * width), bottom - top
        return max(0, left - side), int(top + 0.4 * tall), min(width, right + side), min(height, round(bottom + (BELOW + 0.03) * tall))

    def _refine(self, stop):
        """Yazı alanın kenarına dayanıyor ya da dışına taşıyorsa alanı büyütür; büyüttüyse True."""
        left, top, width, height = self.area
        full_w, full_h = self.place[2:]
        margin = round(0.6 * height)
        y1, y2 = max(0, top - margin), min(full_h, top + height + margin)
        image = self.grab({'left': self.place[0], 'top': self.place[1] + y1, 'width': full_w, 'height': y2 - y1})
        masks = [(l - self.place[0], t - self.place[1], w, h) for l, t, w, h in self.windows.own_areas()]
        boxes = [(x, y + y1, w, h) for x, y, w, h in self._eyes().boxes(image)]
        rows = merge_rows([b for b in boxes if not any(_touch(b, m) for m in masks)])
        center = left + width / 2
        for group in blocks(rows):
            l, t, r, b = extent_of(group)
            line = statistics.median(row[3] for row in group)
            inside = min(b, top + height) - max(t, top)
            aligned = abs((l + r) / 2 - center) < 0.04 * full_w
            if inside < 0.5 * line or not aligned or line > 0.1 * full_h or line < 0.15 * height:
                continue
            new = union((left, top, left + width, top + height), (l - line, t - 0.5 * line, r + line, b + 0.5 * line))
            for row in rows:  # yandaki yazı (menü, gösterge) alana girmesin
                if row not in group and row[1] < new[3] and row[1] + row[3] > new[1]:
                    if row[0] + row[2] <= l:
                        new = (min(left, max(new[0], (row[0] + row[2] + l) / 2)), *new[1:])
                    elif row[0] >= r:
                        new = (*new[:2], max(left + width, min(new[2], (row[0] + r) / 2)), new[3])
            new = (max(0, round(new[0])), max(0, round(new[1])), min(full_w, round(new[2])), min(full_h, round(new[3])))
            new = (new[0], new[1], new[2] - new[0], new[3] - new[1])
            grown = max(new[2] - width, new[3] - height)
            if grown > 0.25 * line and new[3] < 0.3 * full_h:
                log.info('Altyazı alanı genişletildi')
                self.area = new
                self._send(self._absolute(), stop)
                self._remember()
                return True
        return False


def _touch(box, mask):
    return box[0] < mask[0] + mask[2] and mask[0] < box[0] + box[2] and box[1] < mask[1] + mask[3] and mask[1] < box[1] + box[3]


def _inside(found, area):
    """Bulunan yerin ortası, eldeki alanın içinde mi?"""
    x, y = found[0] + found[2] / 2, found[1] + found[3] / 2
    return area[0] <= x <= area[0] + area[2] and area[1] <= y <= area[1] + area[3]
