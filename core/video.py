"""Penceredeki videonun yerini bulma.

Video, arka arkaya karelerde sürekli değişen en büyük bölgedir. Değişen yazılar (sohbet, liste, altyazı) sayılmaz; bulunan
bölge, videonun kenarına ya da düz renkli sayfa zeminine dayanana kadar büyütülür. Oyunda ve tam ekran filmde sonuç pencerenin tamamıdır.
"""
from collections import deque

import cv2
import numpy as np

STEP = 4               # görüntü bu oranda küçültülür
CELL = 4               # küçük görüntüde bir hücre (16 ekran pikseli)
FRAMES, MOVING = 6, 3  # son altı karşılaştırmanın en az üçünde değişen yer hareketlidir
EMPTY = 0.008          # videonun dışında bundan az içerik varsa sayfa değil, düz zeminli bir görüntüdür
SMALLEST = 0.03        # pencerenin bu kadarından küçük hareket (küçük resim, simge) video değildir
KEEP = 10              # videonun sınırı son bu kadar ölçümün ortancasıdır
BORDER = 0.45          # videonun kenarı: çizginin en az bu kadarında renk keskin değişir
FULL = 0.8             # pencerenin bu kadarını kaplıyorsa sayfa değil, oyun ya da tam ekran filmdir


def _cells(mask):
    h, w = mask.shape[0] // CELL, mask.shape[1] // CELL
    return mask[:h * CELL, :w * CELL].reshape(h, CELL, w, CELL).mean(axis=(1, 3))


class VideoArea:
    def __init__(self):
        self.reset()

    def reset(self):
        self._last = None
        self._changes = deque(maxlen=FRAMES)
        self._found = deque(maxlen=KEEP)
        self._texts = ()
        self.rect = None      # pencereye göre (sol, üst, sağ, alt)
        self.full = False

    def update(self, image, texts):
        """Yeni kare. texts: karedeki yazıların [(x, y, w, h)] yerleri. Sayfa kaydıysa ya da değiştiyse True."""
        color = image[::STEP, ::STEP, :3].copy()
        small = cv2.cvtColor(color, cv2.COLOR_BGR2GRAY)
        last, self._last = self._last, small
        before, self._texts = self._texts, tuple(texts)
        if last is None or last.shape != small.shape:
            return False
        change = _cells(cv2.absdiff(small, last) > 8) > 0.1
        if self._page_moved(last, change):
            self.reset()
            self._last, self._texts = small, tuple(texts)
            return True
        size, moving = STEP * CELL, change.copy()
        for x, y, w, h in (*before, *texts):
            moving[max(0, int(y / size) - 1):int((y + h) / size) + 2, max(0, int(x / size) - 1):int((x + w) / size) + 2] = False
        self._changes.append(moving)
        rect = self._locate(small, color, texts)
        if rect:
            self._found.append(rect)
            a = np.array(self._found)
            self.rect = tuple(int(v) for v in np.median(a, axis=0))
            height, width = image.shape[:2]
            self.full = (self.rect[2] - self.rect[0]) * (self.rect[3] - self.rect[1]) > FULL * width * height
        return False

    def _page_moved(self, last, change):
        """Videonun altındaki ve üstündeki durağan içerik (başlık, açıklama) bir anda değiştiyse sayfa kaymıştır."""
        if not self.rect or self.full:
            return False
        left, top, right, bottom = (round(v / STEP / CELL) for v in self.rect)
        content = self._content(last)
        content[max(0, top - 1):bottom + 2] = False
        content[:, :left] = content[:, right:] = False
        return content.sum() > 40 and change[content].mean() > 0.5

    @staticmethod
    def _content(small):
        """Düz zemin olmayan hücreler."""
        return _cells(cv2.absdiff(small, cv2.blur(small, (9, 9))) > 8) > 0.05

    @staticmethod
    def _step(color):
        """Yan yana iki sütun arasındaki keskin renk basamağı: [satır, sütun]; sütun, basamağın sağıdır.

        YouTube videonun çevresini onun renkleriyle hafifçe aydınlatır; bu yumuşak geçişte basamak olmaz.
        """
        d = np.zeros(color.shape[:2], np.int16)
        d[:, 1:] = np.abs(color[:, 1:].astype(np.int16) - color[:, :-1]).max(axis=2)
        around = np.zeros_like(d)
        around[:, 1:] = d[:, :-1]
        around[:, :-1] = np.maximum(around[:, :-1], d[:, 1:])
        return (d > 3) & (d > 2 * around)

    def _locate(self, small, color, texts):
        if len(self._changes) < MOVING:
            return None
        moving = (np.sum(self._changes, axis=0) >= MOVING).astype(np.uint8)
        moving = cv2.morphologyEx(moving, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        count, _, stats, _ = cv2.connectedComponentsWithStats(moving, connectivity=8)
        if count < 2:
            return None
        for x, y, w, h, _ in sorted(stats[1:], key=lambda s: -s[2] * s[3])[:3]:
            if w * h < SMALLEST * moving.size:
                break
            rect = self._frame((x, y, w, h), small, color, texts)
            if not self._is_chat(rect, texts) and not self._beside(rect):
                return rect
        return None

    def _beside(self, rect):
        """Bilinen videonun dışında ve ondan küçük mü? (sohbet, önizleme; orada yazı aranmadığı için sohbet olduğu anlaşılmaz)"""
        if not self.rect:
            return False
        a, b = self.rect, rect
        apart = b[0] >= a[2] or b[2] <= a[0] or b[1] >= a[3] or b[3] <= a[1]
        return apart and (b[2] - b[0]) * (b[3] - b[1]) < (a[2] - a[0]) * (a[3] - a[1])

    @staticmethod
    def _is_chat(rect, texts):
        """Dar, uzun ve yazı dolu: kayan sohbet."""
        left, top, right, bottom = rect
        rows = [y for x, y, w, h in texts if left <= x + w / 2 <= right and top <= y <= bottom]
        return bottom - top > right - left and len(rows) > 7

    def _frame(self, part, small, color, texts):
        """Hareketli parçayı videonun kenarlarına kadar büyütür: pencereye göre (sol, üst, sağ, alt)."""
        x, y, w, h = part
        left, top, right, bottom = (int(v) * CELL for v in (x, y, x + w, y + h))
        height, width = small.shape
        paper = np.median(np.concatenate([small[:, 2], small[:, -3], small[-3]]))  # sayfanın zemin rengi

        def blank(part):
            return np.abs(part.astype(np.int16) - paper).max() < 6

        across, down = self._step(color), self._step(color.transpose(1, 0, 2)).T
        plain = np.ones(small.shape, bool)
        for x, y, w, h in texts:  # altyazının arkasındaki kutunun kenarı videonun kenarı değildir
            box = slice(max(0, int((y - 0.5 * h) / STEP)), int((y + 1.5 * h) / STEP) + 1), slice(max(0, int((x - h) / STEP)), int((x + w + h) / STEP) + 1)
            plain[box] = False

        def border(step, line):
            known = plain[line]
            return (step[line] & known).sum() >= BORDER * max(known.sum(), 0.3 * known.size)

        def grow(edge, step, limit, line, is_border):
            while edge != limit and not blank(line(edge)) and not is_border(edge):
                edge += step
            return edge
        for _ in range(2):  # yanlar genişleyince üst ve alt sınır da değişebilir
            left = grow(left, -1, 0, lambda i: small[top:bottom, i - 1:i + 1], lambda i: border(across, np.s_[top:bottom, i]))
            right = grow(right, 1, width, lambda i: small[top:bottom, i - 1:i + 1], lambda i: border(across, np.s_[top:bottom, i]))
            top = grow(top, -1, 0, lambda i: small[i - 1:i + 1, left:right], lambda i: border(down, np.s_[i, left:right]))
            bottom = grow(bottom, 1, height, lambda i: small[i - 1:i + 1, left:right], lambda i: border(down, np.s_[i, left:right]))
        outside = self._content(small)
        outside[top // CELL:bottom // CELL + 1, left // CELL:right // CELL + 1] = False
        for x, y, w, h in texts:  # ortadaki altyazı sayfa içeriği değildir
            if abs(x + w / 2 - width * STEP / 2) < 0.06 * width * STEP:
                size = STEP * CELL
                outside[max(0, int(y / size) - 1):int((y + h) / size) + 2, max(0, int(x / size) - 1):int((x + w) / size) + 2] = False
        if outside.mean() < EMPTY:  # düz duvar önünde konuşan biri: zemin sayfanın değil, görüntünün zeminidir
            return 0, 0, width * STEP, height * STEP
        return left * STEP, top * STEP, right * STEP, bottom * STEP
