"""Ekran yakalama ve OCR öncesi görüntü işleme."""
import threading

import cv2
import mss
import numpy as np

_local = threading.local()


def grab(region):
    """Bölgeyi BGRA dizi olarak yakalar. mss nesnesi iş parçacığı başına bir kez açılır."""
    sct = getattr(_local, 'sct', None)
    if sct is None:
        factory = getattr(mss, 'MSS', None) or mss.mss  # mss 10.2 öncesi yalnızca mss.mss içerir
        sct = _local.sct = factory()
    try:
        return np.array(sct.grab(region))
    except Exception:
        # Ekran çözünürlüğü değişince ya da kilit ekranından dönünce eski tutamaç geçersiz kalabilir.
        _local.sct = None
        raise


def region_of(settings):
    return {k: settings[k] for k in ('top', 'left', 'width', 'height')}


def region_valid(settings):
    return settings['width'] >= 10 and settings['height'] >= 10


def _is_light_background(gray, threshold):
    h, w = gray.shape
    k = max(1, min(h, w) // 4)
    corners = (gray[:k, :k], gray[:k, w - k:], gray[h - k:, :k], gray[h - k:, w - k:])
    return float(np.mean([c.mean() for c in corners])) > threshold


def binarize(img, mode, s):
    """Görüntüyü Tesseract'ın beklediği siyah yazı / beyaz zemin biçimine getirir.

    `mode` üç temel moddan biri ya da otomatik modun ek adaylarıdır ('otsu', 'renkli').
    """
    if mode in ('renk_filtresi', 'renkli'):
        hsv = cv2.cvtColor(cv2.cvtColor(img, cv2.COLOR_BGRA2BGR), cv2.COLOR_BGR2HSV)
        if mode == 'renkli':  # doygun ve parlak renkli yazı (sarı, camgöbeği, yeşil...)
            low, high = (0, 90, 150), (180, 255, 255)
        else:
            low = tuple(s[f'renk_alt_sinir_{c}'] for c in 'hsv')
            high = tuple(s[f'renk_ust_sinir_{c}'] for c in 'hsv')
        if low[0] <= high[0]:
            mask = cv2.inRange(hsv, low, high)
        else:  # kırmızı gibi H ekseninin iki ucuna yayılan renkler
            mask = cv2.bitwise_or(cv2.inRange(hsv, low, (180, *high[1:])), cv2.inRange(hsv, (0, *low[1:]), high))
        return cv2.bitwise_not(mask)

    gray = cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
    if mode == 'otsu':
        _, out = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        return out if np.count_nonzero(out) * 2 > out.size else cv2.bitwise_not(out)
    light = s['otomatik_ters_cevirme'] and _is_light_background(gray, s['otomatik_ters_cevirme_esigi'])
    if mode == 'adaptif_esik':
        # Uyarlamalı eşik düz zemini beyaza çeker; koyu zeminde açık yazı için gri görüntü önce tersine çevrilir.
        return cv2.adaptiveThreshold(gray if light else cv2.bitwise_not(gray), 255,
                                     cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
    _, out = cv2.threshold(gray, s['esik_degeri'], 255, cv2.THRESH_BINARY if light else cv2.THRESH_BINARY_INV)
    return out


def text_height(binary):
    """Harf benzeri lekelerin ortanca yüksekliği (piksel); bulunamazsa 0."""
    ink = cv2.bitwise_not(binary)
    if np.count_nonzero(ink) * 2 > ink.size:
        ink = binary
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    heights = stats[1:, cv2.CC_STAT_HEIGHT]
    widths = stats[1:, cv2.CC_STAT_WIDTH]
    ok = (heights >= 4) & (heights < binary.shape[0] * 0.9) & (widths < binary.shape[1] * 0.3)
    return float(np.median(heights[ok])) if ok.any() else 0.0


SMALL_TEXT = 8  # ortanca harf yüksekliği bunun altındaysa görüntü iki kat büyütülür


def _soften(img, binary, s, mode):
    """Renk maskesini yazının özgün yumuşak kenarlarıyla birleştirir.

    Keskin siyah-beyaz maske ince harfleri ve kelime aralarını bozar ("It is" -> "Itis"). Burada maske yalnızca
    zemini siler; harflerin kenar yumuşatması gri tonlarıyla Tesseract'a kalır.
    """
    ink = cv2.bitwise_not(binary)
    if np.count_nonzero(ink) * 2 > ink.size:
        return ink  # açık zeminde koyu yazı: maske zemini seçmiştir
    near = cv2.dilate(ink, np.ones((3, 3), np.uint8))
    floor = (s['renk_alt_sinir_v'] if mode == 'renk_filtresi' else 150) * 0.5
    gray = cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY).astype(np.float32)
    out = (255 - np.clip((gray - floor) * (255 / (255 - floor)), 0, 255)).astype(np.uint8)
    out[near == 0] = 255
    return out


def prepare(img, mode, s):
    """Büyütme ayarını da uygulayarak OCR'a verilecek görüntüyü (koyu yazı, açık zemin) üretir."""
    scale = s.get('ocr_buyutme', 'otomatik')
    binary = binarize(img, mode, s)
    if scale == 'otomatik':
        scale = 2 if 0 < text_height(binary) < SMALL_TEXT else 1
    scale = int(scale)
    if scale > 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        binary = binarize(img, mode, s)
    if mode in ('renk_filtresi', 'renkli'):
        return _soften(img, binary, s, mode)
    if np.count_nonzero(binary) * 2 < binary.size:
        return cv2.bitwise_not(binary)  # Tesseract koyu yazı / açık zeminde daha hızlıdır
    return binary


def looks_unchanged(a, b):
    """İki ikili görüntü aynı metni mi gösteriyor? Tek piksellik kenar titremesi değişiklik sayılmaz."""
    if a is None or b is None or a.shape != b.shape:
        return False
    diff = cv2.absdiff(a, b)
    changed = cv2.countNonZero(diff)
    if changed == 0:
        return True
    if changed > diff.size * 0.01:
        return False
    return cv2.countNonZero(cv2.erode(diff, np.ones((2, 2), np.uint8))) < 2
