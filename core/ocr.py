"""Tesseract OCR.

Kurulu Tesseract'ın DLL'i (libtesseract) süreç içine yüklenir: dil modeli bir kez açılır ve her taramada
yeni bir tesseract.exe başlatılmaz. DLL yüklenemezse pytesseract ile eski yönteme dönülür.
"""
import ctypes
import glob
import logging
import os
import sys
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from . import imaging, rapid
from .languages import find_tessdata
from .textutil import clean_text

log = logging.getLogger('sfe.ocr')

PSM = 6  # tek düzgün metin bloğu: altyazı bölgesi için uygundur
AUTO_CANDIDATES = ('renk_filtresi', 'renkli', 'otsu', 'adaptif_esik')
GOOD_ENOUGH = 88  # otomatik modda bu güvene ulaşan ilk aday kabul edilir
RECHECK = 12      # RapidOCR kullanılırken bu kadar okumada bir, hızlı olan Tesseract yeniden yoklanır
GIVE_UP = 8       # RapidOCR bu kadar boş okuyunca Tesseract da bir kez denenir


class OcrError(Exception):
    """kind: 'yol' (Tesseract yok), 'dil' (dil verisi yok), 'motor' (başlatılamadı)."""

    def __init__(self, kind, detail=''):
        super().__init__(f'{kind}: {detail}')
        self.kind = kind


@dataclass
class ReadResult:
    text: str = ''            # temizlenmiş metin; geçerli metin yoksa boş
    raw: str = ''
    confidence: float = 0.0
    mode: str = ''
    ms: float = 0.0
    reason: str = 'metin_yok'  # ok | metin_yok | dusuk_guven | filtre
    binary: np.ndarray = field(default=None, repr=False)


class DllEngine:
    name = 'dll'

    def __init__(self, tesseract_path, tessdata, lang):
        folder = os.path.dirname(os.path.abspath(tesseract_path))
        dlls = sorted(glob.glob(os.path.join(folder, 'libtesseract*.dll')), reverse=True)
        if not dlls:
            raise OSError('libtesseract bulunamadı')
        os.environ.setdefault('OMP_THREAD_LIMIT', '1')  # küçük görüntüde çok iş parçacığı yalnızca işlemci harcar
        with os.add_dll_directory(folder):
            self._lib = ctypes.WinDLL(dlls[0], winmode=0x1100)  # yalnızca DLL'in kendi klasörü ve güvenli yollar
        ptr = ctypes.c_void_p
        for name, result, args in (
            ('Create', ptr, ()), ('Delete', None, (ptr,)), ('End', None, (ptr,)), ('Clear', None, (ptr,)),
            ('Init3', ctypes.c_int, (ptr, ctypes.c_char_p, ctypes.c_char_p)),
            ('SetVariable', ctypes.c_int, (ptr, ctypes.c_char_p, ctypes.c_char_p)),
            ('SetPageSegMode', None, (ptr, ctypes.c_int)),
            ('SetImage', None, (ptr, ctypes.c_char_p) + (ctypes.c_int,) * 4),
            ('SetSourceResolution', None, (ptr, ctypes.c_int)),
            ('GetUTF8Text', ptr, (ptr,)), ('AllWordConfidences', ctypes.POINTER(ctypes.c_int), (ptr,)),
        ):
            func = getattr(self._lib, 'TessBaseAPI' + name)
            func.restype, func.argtypes = result, args
        self._lib.TessDeleteText.argtypes = [ptr]
        self._lib.TessDeleteIntArray.argtypes = [ctypes.POINTER(ctypes.c_int)]
        self._api = self._lib.TessBaseAPICreate()
        encoding = 'mbcs' if sys.platform == 'win32' else 'utf-8'
        if self._lib.TessBaseAPIInit3(self._api, tessdata.encode(encoding), lang.encode('ascii')) != 0:
            self._lib.TessBaseAPIDelete(self._api)
            self._api = None
            raise OSError('dil modeli açılamadı')
        self._lib.TessBaseAPISetVariable(self._api, b'debug_file', b'nul')
        self._lib.TessBaseAPISetPageSegMode(self._api, PSM)

    def read(self, binary):
        binary = np.ascontiguousarray(binary)
        h, w = binary.shape
        lib, api = self._lib, self._api
        lib.TessBaseAPISetImage(api, binary.tobytes(), w, h, 1, w)
        lib.TessBaseAPISetSourceResolution(api, 70)
        text_ptr = lib.TessBaseAPIGetUTF8Text(api)
        if not text_ptr:
            return '', []
        text = ctypes.string_at(text_ptr).decode('utf-8', 'replace')
        lib.TessDeleteText(text_ptr)
        conf_ptr = lib.TessBaseAPIAllWordConfidences(api)
        confidences = []
        while conf_ptr and conf_ptr[len(confidences)] != -1:
            confidences.append(conf_ptr[len(confidences)])
        if conf_ptr:
            lib.TessDeleteIntArray(conf_ptr)
        lib.TessBaseAPIClear(api)
        return ' '.join(text.split()), confidences

    def close(self):
        if self._api:
            self._lib.TessBaseAPIEnd(self._api)
            self._lib.TessBaseAPIDelete(self._api)
            self._api = None


class SubprocessEngine:
    """Her okumada tesseract.exe çalıştırır (yavaş ama her kurulumda çalışır)."""
    name = 'pytesseract'

    def __init__(self, tesseract_path, tessdata, lang):
        import pytesseract
        self._module = pytesseract
        pytesseract.pytesseract.tesseract_cmd = tesseract_path
        self._lang = lang
        self._config = f'--psm {PSM}'
        # pytesseract Windows'ta boşluklu yolu --tessdata-dir ile geçiremiyor; ortam değişkeni sorunsuz çalışır
        os.environ['TESSDATA_PREFIX'] = tessdata

    def read(self, binary):
        data = self._module.image_to_data(binary, lang=self._lang, config=self._config,
                                          output_type=self._module.Output.DICT)
        return ' '.join(t for t in data['text'] if t.strip()), [float(c) for c in data['conf'] if float(c) >= 0]

    def close(self):
        pass


class Reader:
    """Ayarlara göre motoru açar, görüntüyü hazırlar ve metni okur. İş parçacığı güvenlidir."""

    def __init__(self, data_dir):
        self._data_dir = data_dir
        self._lock = threading.RLock()
        self._engine = None
        self._engine_key = None
        self._auto_mode = AUTO_CANDIDATES[0]
        self._misses = 0
        self._use_rapid = False   # son okumada Tesseract yetmedi
        self._rapid_reads = self._rapid_misses = 0

    @property
    def engine_name(self):
        return self._engine.name if self._engine else None

    def _get_engine(self, s):
        key = (s['tesseract_yolu'], s['kaynak_dil'], s['ocr_motoru'])
        if self._engine and key == self._engine_key:
            return self._engine
        path, lang, kind = key
        if not os.path.isfile(path):
            raise OcrError('yol', path)
        tessdata = find_tessdata(lang, path, self._data_dir)
        if not tessdata:
            raise OcrError('dil', lang)
        self.close()
        if kind == 'otomatik':
            try:
                self._engine = DllEngine(path, tessdata, lang)
            except (OSError, AttributeError) as e:
                log.warning('Tesseract DLL kullanılamadı (%s); tesseract.exe ile devam ediliyor', e)
        if self._engine is None:
            self._engine = SubprocessEngine(path, tessdata, lang)
        self._engine_key = key
        log.info('OCR motoru: %s, dil: %s', self._engine.name, lang)
        return self._engine

    def close(self):
        with self._lock:
            if self._engine:
                self._engine.close()
            self._engine = self._engine_key = None

    def signature(self, img, s):
        """Kare değişti mi karşılaştırması için, o an kullanılan modun ikili görüntüsü."""
        mode = self._auto_mode if s['isleme_modu'] == 'otomatik' else s['isleme_modu']
        return imaging.binarize(img, mode, s)

    def _read_mode(self, engine, img, mode, s):
        binary = imaging.prepare(img, mode, s)
        raw, confidences = engine.read(binary)
        confidences = [c for c in confidences if c > 0]
        result = ReadResult(raw=raw, mode=mode, binary=binary)
        if not raw or not confidences:
            return result
        result.confidence = sum(confidences) / len(confidences)
        if result.confidence < s['ocr_guven_esigi']:
            result.reason = 'dusuk_guven'
            return result
        text = clean_text(raw, s['kaynak_dil'])
        result.text, result.reason = (text, 'ok') if text else ('', 'filtre')
        return result

    def read(self, img, s):
        start = time.perf_counter()
        with self._lock:
            kind, able = s['ocr_motoru'], rapid.available(s['kaynak_dil'])
            if kind == 'rapid' and able:
                best = self._read_rapid(img, s)
            elif kind == 'otomatik' and able and s['isleme_modu'] == 'otomatik':
                best = self._read_hybrid(img, s)
            else:
                best = self._read_tesseract(img, s)
        best.ms = (time.perf_counter() - start) * 1000
        return best

    def _read_tesseract(self, img, s):
        engine = self._get_engine(s)
        if s['isleme_modu'] != 'otomatik':
            return self._read_mode(engine, img, s['isleme_modu'], s)
        best = None
        # Son başarılı aday önce denenir; çoğu karede tek okuma yeterli olur.
        for mode in self._candidates():
            result = self._read_mode(engine, img, mode, s)
            if best is None or self._score(result) > self._score(best):
                best = result
            if result.text and result.confidence >= GOOD_ENOUGH:
                break
        if best.text:
            self._auto_mode = best.mode
        self._misses = 0 if best.text else self._misses + 1
        return best

    def _read_hybrid(self, img, s):
        """Kolay görüntüde Tesseract (~15 ms), emin olamadığında RapidOCR (~100 ms)."""
        if self._use_rapid:
            best = self._read_rapid(img, s)
            if not best.text:
                self._rapid_reads = 0
                self._rapid_misses += 1
                if self._rapid_misses % GIVE_UP == 0:
                    best = self._quick(img, s) or best
                return best
            self._rapid_misses = 0
            # Yazı yeni çıktığında ve sonra arada bir: hızlı motor aynı metni okuyorsa ona dönülür
            if self._rapid_reads % RECHECK == 0:
                quick = self._quick(img, s)
                self._use_rapid = not (quick and quick.text == best.text and quick.confidence >= GOOD_ENOUGH)
            self._rapid_reads += 1
            return best
        try:
            best = self._read_tesseract(img, s)
        except OcrError as e:
            if e.kind not in ('yol', 'dil'):
                raise
            return self._read_rapid(img, s)  # Tesseract ya da dil verisi olmasa da çalışır
        if best.text and best.confidence >= GOOD_ENOUGH:
            return best
        other = self._read_rapid(img, s)
        if other.text and (not best.text or other.confidence >= best.confidence):
            self._use_rapid, self._rapid_reads, self._rapid_misses, self._misses = True, 1, 0, 0
            return other
        if not best.text and self._misses > 2:
            # Yazısız, hareketli sahne: RapidOCR yazı olmadığını Tesseract'tan çok daha çabuk anlar
            self._use_rapid, self._rapid_reads, self._rapid_misses = True, 0, 0
        return best

    def _quick(self, img, s):
        try:
            return self._read_mode(self._get_engine(s), img, self._auto_mode, s)
        except OcrError:
            return None

    def ready_without_tesseract(self, s):
        return rapid.available(s['kaynak_dil']) and (s['ocr_motoru'] == 'rapid' or (s['ocr_motoru'], s['isleme_modu']) == ('otomatik', 'otomatik'))

    def _read_rapid(self, img, s):
        raw, confidence = rapid.shared().read(img)
        result = ReadResult(raw=raw, mode='rapid', confidence=confidence, binary=img)
        if not raw:
            return result
        if confidence < s['ocr_guven_esigi']:
            result.reason = 'dusuk_guven'
            return result
        text = clean_text(raw, s['kaynak_dil'])
        result.text, result.reason = (text, 'ok') if text else ('', 'filtre')
        return result

    def retry_all_modes(self):
        self._misses = 0
        self._use_rapid = False

    def _candidates(self):
        """Son başarılı aday önce gelir. Ekranda metin yokken her karede yalnızca bir başka aday sırayla denenir."""
        others = [m for m in AUTO_CANDIDATES if m != self._auto_mode]
        if self._misses:
            others = [others[self._misses % len(others)]]
        return [self._auto_mode, *others]

    @staticmethod
    def _score(result):
        letters = sum(c.isalpha() for c in result.text)
        return result.confidence * min(1.0, 0.4 + letters / 20) if letters else 0.0
