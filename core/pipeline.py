"""Tarama ve çeviri iş parçacıkları.

Tarama: yakala -> kare değişmediyse OCR'ı atla -> oku -> tekrar mı? -> çeviriye ver.
Çeviri ayrı iş parçacığındadır; yavaş bir yanıt taramayı durdurmaz. Arayüze `emit(olay)` ile haber verilir:
  ortu(box, keep): gerçek altyazının yeri | ceviri(text, source, replace, names, plain[, ms, cached, service]) | canli | hata(kind) | durum(paused) | ocr_hatasi(kind) | uyari(kind) | dil(lang)
"""
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass

from . import capture, imaging, rapid
from .detect import LATIN, LanguageWatcher
from .ocr import OcrError
from .finder import text_box
from .rolling import RollingCaption
from .speakers import translate_spoken
from .textutil import (apply_rules, is_growing, is_same, long_enough, looks_complete, parse_rules)
from .languages import same_language
from .translate import TranslationError

log = logging.getLogger('sfe.akis')

BLANK_SCANS = 2        # bu kadar boş taramadan sonra altyazı ekrandan kalkmış sayılır
CHECK_GAP = 0.1        # harf harf yazılan metinde iki kontrol arası
BLACK_SCANS = 20       # bu kadar tarama boyunca bölge simsiyahsa ekranın yakalanıp yakalanmadığına bakılır
MAX_PENDING = 2        # hizmet yavaşsa en eski bekleyen satır bırakılır
RETRY_DELAYS = (1, 3, 6)
SCRIPT_CHECK, SCRIPT_CHECK_SLOW = 1, 5  # Latin harfli olmayan dilde okunan karelerin dilini yoklama aralığı (sn)
RETRYABLE = ('ag', 'hiz', 'servis')


@dataclass
class Job:
    text: str
    replace: bool
    generation: int
    created: float
    attempt: int = 0
    not_before: float = 0.0


class Pipeline:
    def __init__(self, settings, reader, translator, history, emit, grab=imaging.grab, channel=0):
        self.settings = settings
        self.reader = reader
        self.translator = translator
        self.history = history
        self.emit = emit
        self.channel = channel
        self._grab = grab
        self.in_place = lambda: True  # izlenen pencere kaydıysa okunmaz: alanda başka bir şey vardır
        self.languages = LanguageWatcher()
        self._rolling = RollingCaption()
        self._script_time, self._script_checks = 0.0, 0
        self.paused = True
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._once = threading.Event()
        self._hold = threading.Event()   # önizleme / alan seçimi sırasında tarama bekler
        self._jobs = deque()
        self._jobs_ready = threading.Condition()
        self._generation = 0
        self.context = deque(maxlen=5)
        self.stats = {'tarama': 0, 'ocr': 0, 'atlanan': 0, 'ceviri': 0, 'onbellek': 0}
        self._reset_scan()

    # --- Dışarıdan kullanılanlar ---

    def start(self):
        for target in (self._scan_loop, self._translate_loop):
            threading.Thread(target=target, name=target.__name__, daemon=True).start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        with self._jobs_ready:
            self._jobs_ready.notify_all()

    def set_paused(self, paused):
        if paused == self.paused:
            return
        self.paused = paused
        self.reset()
        self._wake.set()
        log.info('Çeviri %s', 'duraklatıldı' if paused else 'başlatıldı')
        self.emit({'type': 'durum', 'paused': paused})

    def hold(self, on):
        if on:
            self._hold.set()
        else:
            self.reset()
            self._hold.clear()
            self._wake.set()

    def translate_once(self):
        """Duraklatılmış olsa bile o an ekrandaki metni bir kez çevirir."""
        self._once.set()
        self._wake.set()

    def reset(self):
        """Bölge, ayar ya da duraklatma değişince önceki metin ve bağlam geçersizdir."""
        with self._jobs_ready:
            self._generation += 1
            self._jobs.clear()
            self.context.clear()
        self._reset_requested = True

    def region_changed(self):
        self.reset()
        self._wake.set()

    @property
    def last_read(self):
        """Son okuma (arayüzdeki süre ve güven bilgisi için); yoksa None."""
        return self._last_result

    # --- Tarama ---

    def _reset_scan(self):
        self._reset_requested = False
        self.last_text = ''
        self._signature = None
        self._last_result = None
        self._blank = 0
        self._black = 0
        self._rolling.reset()
        self._covered = ''  # yeri bildirilen son metin

    def _scan_loop(self):
        while not self._stop.is_set():
            once = self._once.is_set()
            if self._hold.is_set() or (self.paused and not once):
                self._wake.wait(0.5)
                self._wake.clear()
                continue
            start = time.monotonic()
            delay = self.settings['kontrol_araligi']
            try:
                if once:
                    self._once.clear()
                    self._reset_requested = True
                if self.settings['sesten_cevir'] and not once and not self.channel:
                    delay = 1.0  # metin sesten geliyor
                elif not imaging.region_valid(self.settings):
                    delay = 1.0
                    if once:
                        self.emit({'type': 'ocr_hatasi', 'kind': 'bolge'})
                else:
                    self.scan_once()
            except OcrError as e:
                log.error('OCR başlatılamadı: %s', e)
                self.set_paused(True)
                self.emit({'type': 'ocr_hatasi', 'kind': e.kind})
            except Exception:
                log.exception('Taramada beklenmeyen hata')
                delay = 2.0
            self._wake.wait(max(0.01, delay - (time.monotonic() - start)))
            self._wake.clear()

    def _read(self, img, signature):
        self.stats['ocr'] += 1
        self._signature = signature
        self._last_result = self.reader.read(img, self.settings)
        r = self._last_result
        return r

    def scan_once(self):
        if self._reset_requested:
            self._reset_scan()
            self.reader.retry_all_modes()
        s, region = self.settings, imaging.region_of(self.settings)
        generation = self._generation
        self.stats['tarama'] += 1
        img = self._grab(region)
        if not self.in_place():
            return
        self._check_black(img, region)
        signature = self.reader.signature(img, s)
        if s['degismeyen_kareyi_atla'] and self._last_result and imaging.looks_unchanged(self._signature, signature):
            self.stats['atlanan'] += 1
            result = self._last_result
        else:
            result = self._read(img, signature)
            self._check_script(img)

        text = result.text
        if not text or not long_enough(text, s['kaynak_metin_min_uzunluk']):
            self._on_blank()
            return
        self._blank = 0
        rolling, chunk = self._rolling.feed(text, time.monotonic())
        if chunk:
            self._submit(Job(chunk, False, generation, time.time()))
            self._watch_latin(chunk)
        if rolling:
            self._cover(img, text, region, True)
            self.last_text = text
            self.emit({'type': 'canli'})
            return
        if self._is_repeat(text):
            self.emit({'type': 'canli'})
            return
        self._cover(img, text, region, is_growing(text, self.last_text))
        text = self._wait_until_typed(text, region)
        if self._is_repeat(text) or generation != self._generation:
            return
        replace = is_growing(text, self.last_text)
        self.last_text = text
        self._submit(Job(text, replace, generation, time.time()))
        self._watch_latin(text)

    def _cover(self, img, text, region, keep):
        """Çeviri gerçek altyazının üstünü kapatacaksa yazının ekrandaki yerini bildirir."""
        if self.settings['konum_modu'] != 'bolge_uzeri' or text == self._covered or not rapid.installed():
            return
        self._covered = text
        box = text_box(img)
        if box and not self._reset_requested:
            x, y, w, h = box
            self.emit({'type': 'ortu', 'box': (region['left'] + x, region['top'] + y, w, h), 'keep': keep})

    def _watch_latin(self, text):
        if self.settings['kaynak_dil'] in LATIN:
            self._watch_language(text)

    def _watch_language(self, text):
        s = self.settings
        if self.channel or not s['otomatik_dil']:
            return
        try:
            lang = self.languages.add(text, s['kaynak_dil'], s['hedef_dil'])
        except Exception as e:
            log.warning('Dil tanınamadı: %s', e)
            return
        if lang:
            self.emit({'type': 'dil', 'lang': lang})

    def _check_script(self, img):
        """Seçili dil Latin harfli değilse Tesseract Latin yazıyı o dilin harfleriyle okur; kare ayrıca RapidOCR'a okutulur."""
        s, now = self.settings, time.monotonic()
        if self.channel or not s['otomatik_dil'] or s['kaynak_dil'] in LATIN or not rapid.installed():
            return
        if now - self._script_time < (SCRIPT_CHECK if self._script_checks < 20 else SCRIPT_CHECK_SLOW):
            return
        self._script_time = now
        self._script_checks += 1
        text, confidence = rapid.shared().read(img)
        if confidence >= 90:
            self._watch_language(text)

    def _check_black(self, img, region):
        """Oyun yakalanamıyorsa program sessizce beklemesin; bir kez haber verilir."""
        self._black = self._black + 1 if capture.is_black(img) else 0
        if self._black == BLACK_SCANS and capture.screen_is_black(region):
            log.warning('Ekran görüntüsü siyah geliyor')
            self.emit({'type': 'uyari', 'kind': 'siyah'})

    def _is_repeat(self, text):
        s = self.settings
        if is_growing(text, self.last_text) and s['akilli_benzerlik']:
            return False
        return is_same(text, self.last_text, s['kaynak_metin_benzerlik_esigi'], s['akilli_benzerlik'])

    def _on_blank(self):
        self._blank += 1
        if self._blank == BLANK_SCANS and self.last_text:
            rest = self._rolling.flush()
            self._rolling.reset()
            if rest:
                self._submit(Job(rest, False, self._generation, time.time()))
            self._covered = ''
            self.last_text = ''  # aynı cümle yeniden belirirse yine gösterilsin
            self.history.close_last(channel=self.channel)

    def _wait_until_typed(self, text, region):
        """Oyunlardaki harf harf yazılan metin tamamlanana kadar bekler; cümle bitmişse hiç beklemez."""
        deadline = time.monotonic() + self.settings['yazim_bekleme']
        while not looks_complete(text) and time.monotonic() < deadline and not self._stop.wait(CHECK_GAP):
            img = self._grab(region)
            signature = self.reader.signature(img, self.settings)
            if imaging.looks_unchanged(self._signature, signature):
                break
            newer = self._read(img, signature).text
            if not newer or not is_growing(newer, text):
                break
            text = newer
            self._cover(img, text, region, True)
        return text

    # --- Çeviri ---

    def submit_text(self, text):
        """Ekran dışından gelen satır (sesten çeviri)."""
        if self.paused or is_same(text, self.last_text, 0.95):
            return
        self.last_text = text
        self.history.close_last(channel=self.channel)
        self._submit(Job(text, False, self._generation, time.time()))

    def _submit(self, job):
        with self._jobs_ready:
            if job.generation != self._generation:
                return
            while len(self._jobs) >= MAX_PENDING:
                log.info('Hizmet yavaş, eski satır atlandı')
                self._jobs.popleft()
            self._jobs.append(job)
            self._jobs_ready.notify()

    def _next_job(self):
        with self._jobs_ready:
            while not self._stop.is_set():
                if self._jobs:
                    # yeni satır geldiyse yeniden denenecek eski satır bırakılır
                    while len(self._jobs) > 1 and self._jobs[0].attempt:
                        self._jobs.popleft()
                    wait = self._jobs[0].not_before - time.monotonic()
                    if wait <= 0:
                        return self._jobs.popleft()
                    self._jobs_ready.wait(wait)
                else:
                    self._jobs_ready.wait()
        return None

    def _translate_loop(self):
        while not self._stop.is_set():
            job = self._next_job()
            if job is None:
                return
            try:
                self.translate_job(job)
            except TranslationError as e:
                self.emit({'type': 'hata', 'kind': e.kind})
                if e.kind in RETRYABLE and job.attempt < len(RETRY_DELAYS):
                    job.not_before = time.monotonic() + RETRY_DELAYS[job.attempt]
                    job.attempt += 1
                    with self._jobs_ready:
                        if job.generation == self._generation:
                            self._jobs.appendleft(job)
            except Exception:
                log.exception('Çeviride beklenmeyen hata')
                self.emit({'type': 'hata', 'kind': 'servis'})

    def translate_job(self, job):
        s = self.settings
        source = apply_rules(job.text, parse_rules(s['kaynak_duzeltmeleri']))
        lines = s['baglam_satir_sayisi']
        context = '\n'.join(list(self.context)[-lines:]) if lines else None
        rules = parse_rules(s['ceviri_duzeltmeleri'])
        result = translate_spoken(self.translator, source, s, context or None, lambda t: apply_rules(t, rules))
        info = {}
        if not same_language(s['kaynak_dil'], s['hedef_dil']):
            info = {'ms': result.ms, 'cached': result.cached, 'service': result.service}
            self.stats['onbellek' if result.cached else 'ceviri'] += 1
        with self._jobs_ready:
            if job.generation != self._generation:
                return  # bu arada duraklatıldı ya da bölge değişti
            if job.replace and self.context:
                self.context.pop()
            self.context.append(source)
        self.history.add(source, result.text, result.service, start=job.created, replace=job.replace, channel=self.channel)
        self.emit({'type': 'ceviri', 'text': result.text, 'source': source, 'replace': job.replace, 'names': result.names,
                   'plain': result.plain, **info})
