"""RapidOCR (PP-OCR modelleri, ONNX): karmaşık arka plan ve süslü yazı tiplerinde Tesseract'tan çok daha isabetlidir.

Bir okuma ~0,1 sn sürer; bu yüzden otomatik motorda yalnızca Tesseract emin olamayınca devreye girer.
"""
import logging
import threading

import cv2

log = logging.getLogger('sfe.rapid')
LANGUAGES = {'eng', 'chi_sim', 'chi_tra'}  # paketle gelen modelin güvenilir okuduğu diller
BORDER = 24        # kenara yapışık satırlar da bulunsun
SIDE = 960         # algılayıcının gördüğü en uzun kenar
_missing = False


def available(lang):
    return lang in LANGUAGES and installed()


def installed():
    global _missing
    if _missing:
        return False
    import importlib.util
    _missing = importlib.util.find_spec('rapidocr_onnxruntime') is None
    return not _missing


def order_lines(boxes):
    """[(x, y, w, h, metin, güven)] -> yukarıdan aşağı, aynı satırda soldan sağa."""
    lines = []
    for b in sorted(boxes, key=lambda b: b[1] + b[3] / 2):
        middle = b[1] + b[3] / 2
        if lines and abs(middle - lines[-1][0]) < 0.5 * min(b[3], lines[-1][1][0][3]):
            lines[-1][1].append(b)
        else:
            lines.append((middle, [b]))
    return [sorted(line, key=lambda b: b[0]) for _, line in lines]


_shared, _shared_lock = None, threading.Lock()


def shared():
    """Model bir kez yüklenir; bütün okuyucular onu kullanır."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = RapidEngine()
        return _shared


class RapidEngine:
    name = 'rapid'

    def __init__(self, threads=2, side=SIDE):
        from rapidocr_onnxruntime import RapidOCR
        self._lock = threading.Lock()
        self._ocr = RapidOCR(intra_op_num_threads=threads, inter_op_num_threads=1, width_height_ratio=-1,
                             det_limit_type='max', det_limit_side_len=side)
        log.info('RapidOCR hazır')

    def boxes(self, img):
        """BGRA görüntüdeki satırlar: [(x, y, genişlik, yükseklik, metin, güven 0-100)]"""
        img = cv2.copyMakeBorder(cv2.cvtColor(img, cv2.COLOR_BGRA2BGR), BORDER, BORDER, BORDER, BORDER, cv2.BORDER_REPLICATE)
        with self._lock:
            found, _ = self._ocr(img, use_cls=False)
        result = []
        for points, text, score in found or []:
            xs, ys = [p[0] for p in points], [p[1] for p in points]
            result.append((min(xs) - BORDER, min(ys) - BORDER, max(xs) - min(xs), max(ys) - min(ys), text, float(score) * 100))
        return result

    def detect(self, img):
        """Yalnızca yazıların yerleri: [(x, y, w, h)]. Görüntü önce küçültülür; kütüphane kendi sınır ayarını uygulamıyor."""
        scale = min(1.0, SIDE / max(img.shape[:2]))
        small = img[:, :, :3]
        if scale < 1:
            small = cv2.resize(small, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        small = cv2.copyMakeBorder(small, BORDER, BORDER, BORDER, BORDER, cv2.BORDER_REPLICATE)
        with self._lock:
            found, _ = self._ocr.text_det(small)
        result = []
        for points in found if found is not None else ():
            (x1, y1), (x2, y2) = points.min(axis=0), points.max(axis=0)
            result.append(((x1 - BORDER) / scale, (y1 - BORDER) / scale, (x2 - x1) / scale, (y2 - y1) / scale))
        return result

    def recognise(self, img):
        """Tek satırlık görüntüdeki metin ve güveni (0-100)."""
        with self._lock:
            found, _ = self._ocr(cv2.cvtColor(img, cv2.COLOR_BGRA2BGR), use_det=False, use_cls=False)
        text, score = found[0] if found else ('', 0)
        return text, float(score) * 100

    def read(self, img):
        lines = order_lines(self.boxes(img))
        words = [b for line in lines for b in line]
        if not words:
            return '', 0.0
        weight = sum(len(b[4]) for b in words) or 1
        return ' '.join(b[4] for b in words), sum(b[5] * len(b[4]) for b in words) / weight
