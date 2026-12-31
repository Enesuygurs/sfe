"""Altyazının ekranda çıktığı yeri bulma: art arda alınan görüntülerde altyazıya benzeyen satırlar aranır."""
import time

from . import rapid

SIDE = 1600          # tüm ekranda küçük yazılar da seçilsin
FRAME_GAP = 0.5


def lines_like_subtitles(boxes, width, height):
    """Ekranın alt yarısında, ortalanmış ve cümle uzunluğundaki satırlar."""
    result = []
    for x, y, w, h, text, confidence in boxes:
        letters = sum(c.isalpha() for c in text)
        center, middle = (x + w / 2) / width, (y + h / 2) / height
        if (confidence >= 65 and letters >= 5 and abs(center - 0.5) < 0.1 and 0.45 < middle < 0.96
                and 0.012 < h / height < 0.09 and w > 2 * h):
            result.append((x, y, w, h, text))
    return result


def blocks(lines):
    """Alt alta duran satırlar. Üç satırdan uzun öbek altyazı değil, düz yazıdır."""
    groups = []
    for line in sorted(lines, key=lambda b: b[1]):
        if groups and line[1] - (groups[-1][-1][1] + groups[-1][-1][3]) < 0.9 * line[3]:
            groups[-1].append(line)
        else:
            groups.append([line])
    return [g for g in groups if len(g) <= 3]


def region_around(lines, monitor):
    """Satırların çevresi: uzun altyazılar için ekranın %70'i kadar geniş, bir satır daha sığacak kadar yüksek."""
    line = max(b[3] for b in lines)
    top, bottom = min(b[1] for b in lines), max(b[1] + b[3] for b in lines)
    if bottom - top < 1.8 * line:
        top -= 1.3 * line
    top, bottom = max(0, top - 0.5 * line), min(monitor['height'], bottom + 0.5 * line)
    left, right = min(b[0] for b in lines), max(b[0] + b[2] for b in lines)
    half = max(0.35 * monitor['width'], monitor['width'] / 2 - left + line, right - monitor['width'] / 2 + line)
    half = min(half, monitor['width'] / 2)
    return {'left': round(monitor['left'] + monitor['width'] / 2 - half), 'top': round(monitor['top'] + top),
            'width': round(2 * half), 'height': round(bottom - top)}


def find(grab, monitors, engine=None, seconds=12.0):
    """Altyazı bölgesi ya da None. Aynı yerde metni değişen satır kesin altyazıdır; değişmeyen, süre dolunca kabul edilir."""
    engine = engine or rapid.RapidEngine(threads=4, side=SIDE)
    seen = {}  # ekran -> [satır öbekleri]
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for i, m in enumerate(monitors):
            area = {k: m[k] for k in ('left', 'top', 'width', 'height')}
            groups = blocks(lines_like_subtitles(engine.boxes(grab(area)), m['width'], m['height']))
            changed = [(new, old) for new in groups for old in seen.get(i, ()) if _near(old, new) and not _same(old, new)]
            if changed:
                new, old = max(changed, key=lambda pair: _bottom(pair[0]))  # altyazı en alttakidir
                return region_around(old + new, m)
            seen.setdefault(i, []).extend(groups)
        time.sleep(FRAME_GAP)
    # Değişen satır görülmedi: birden çok karede duran en alttaki öbek
    still = [(i, g) for i, groups in seen.items() for g in groups if sum(_near(g, o) and _same(g, o) for o in groups) > 1]
    if not still:
        return None
    screen, group = max(still, key=lambda x: _bottom(x[1]) / monitors[x[0]]['height'])
    return region_around(group, monitors[screen])


def _bottom(group):
    return group[-1][1] + group[-1][3]


def _near(a, b):
    return abs(_bottom(a) - _bottom(b)) < 2.5 * b[-1][3]


def _same(a, b):
    from .textutil import similarity
    return similarity(' '.join(x[4] for x in a), ' '.join(x[4] for x in b)) > 0.75
